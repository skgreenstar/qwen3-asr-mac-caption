import AVFoundation
import CoreMedia
import Foundation
import ScreenCaptureKit

private let outputLock = NSLock()

private func writePacket(_ samples: [Float]) {
    guard !samples.isEmpty else { return }
    var count = UInt32(samples.count).littleEndian
    var packet = Data(bytes: &count, count: MemoryLayout<UInt32>.size)
    samples.withUnsafeBytes { packet.append(contentsOf: $0) }
    outputLock.lock()
    FileHandle.standardOutput.write(packet)
    outputLock.unlock()
}

private final class AudioMixer: @unchecked Sendable {
    private let lock = NSLock()
    private var system: [Float] = []
    private var microphone: [Float] = []
    private let mixed: Bool
    private let sumMixed: Bool

    init(mixed: Bool, sumMixed: Bool) {
        self.mixed = mixed
        self.sumMixed = sumMixed
    }

    func push(_ samples: [Float], microphone isMicrophone: Bool) {
        guard !samples.isEmpty else { return }
        if !mixed {
            writePacket(samples)
            return
        }
        lock.lock()
        if isMicrophone {
            microphone.append(contentsOf: samples)
        } else {
            system.append(contentsOf: samples)
        }
        while system.count >= 512 && microphone.count >= 512 {
            var block = [Float](repeating: 0, count: 512)
            var systemEnergy: Float = 0
            for index in 0..<512 {
                systemEnergy += system[index] * system[index]
            }
            let systemRMS = sqrt(systemEnergy / 512)
            // Laptop speakers leak the system stream into the microphone with
            // a short delay. Summing both creates comb-filtered/echoed speech
            // that severely hurts ASR. Prefer the clean loopback while it is
            // active, and use the microphone when system playback is quiet.
            let useSystem = systemRMS >= 0.0015
            for index in 0..<512 {
                if sumMixed {
                    block[index] = max(-1, min(1, system[index] + microphone[index]))
                } else {
                    block[index] = useSystem ? system[index] : microphone[index]
                }
            }
            system.removeFirst(512)
            microphone.removeFirst(512)
            lock.unlock()
            writePacket(block)
            lock.lock()
        }
        lock.unlock()
    }
}

private final class AudioOutput: NSObject, SCStreamOutput, @unchecked Sendable {
    private let mixer: AudioMixer
    private let microphone: Bool
    private var converter: AVAudioConverter?
    private var converterInputFormat: AVAudioFormat?

    init(mixer: AudioMixer, microphone: Bool) {
        self.mixer = mixer
        self.microphone = microphone
    }

    func stream(
        _ stream: SCStream,
        didOutputSampleBuffer sampleBuffer: CMSampleBuffer,
        of outputType: SCStreamOutputType
    ) {
        guard sampleBuffer.isValid,
              let description = sampleBuffer.formatDescription
        else { return }
        let inputFormat = AVAudioFormat(cmAudioFormatDescription: description)

        let frameCount = AVAudioFrameCount(sampleBuffer.numSamples)
        guard frameCount > 0,
              let input = AVAudioPCMBuffer(pcmFormat: inputFormat, frameCapacity: frameCount)
        else { return }
        input.frameLength = frameCount
        let status = CMSampleBufferCopyPCMDataIntoAudioBufferList(
            sampleBuffer,
            at: 0,
            frameCount: Int32(frameCount),
            into: input.mutableAudioBufferList
        )
        guard status == noErr else { return }

        guard let target = AVAudioFormat(
            commonFormat: .pcmFormatFloat32,
            sampleRate: 16_000,
            channels: 1,
            interleaved: false
        ) else { return }

        let output: AVAudioPCMBuffer
        if inputFormat.commonFormat == .pcmFormatFloat32,
           inputFormat.sampleRate == 16_000,
           inputFormat.channelCount == 1,
           !inputFormat.isInterleaved {
            output = input
        } else {
            if converter == nil || converterInputFormat != inputFormat {
                converter = AVAudioConverter(from: inputFormat, to: target)
                converterInputFormat = inputFormat
            }
            guard let converter else { return }
            let capacity = AVAudioFrameCount(
                ceil(Double(frameCount) * 16_000 / inputFormat.sampleRate) + 32
            )
            guard let converted = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity)
            else { return }
            var supplied = false
            var conversionError: NSError?
            converter.convert(to: converted, error: &conversionError) { _, state in
                if supplied {
                    state.pointee = .noDataNow
                    return nil
                }
                supplied = true
                state.pointee = .haveData
                return input
            }
            guard conversionError == nil else { return }
            output = converted
        }

        guard let channel = output.floatChannelData?[0] else { return }
        let samples = Array(UnsafeBufferPointer(start: channel, count: Int(output.frameLength)))
        mixer.push(samples, microphone: microphone)
    }
}

private final class CaptureRunner: NSObject, SCStreamDelegate, @unchecked Sendable {
    private var stream: SCStream?
    private var outputs: [AudioOutput] = []

    func start(mixed: Bool, sumMixed: Bool) async throws {
        let content = try await SCShareableContent.excludingDesktopWindows(
            false,
            onScreenWindowsOnly: false
        )
        guard let display = content.displays.first else {
            throw NSError(domain: "QwenCaption", code: 1, userInfo: [
                NSLocalizedDescriptionKey: "No display is available for system audio capture."
            ])
        }
        let filter = SCContentFilter(
            display: display,
            excludingApplications: [],
            exceptingWindows: []
        )
        let configuration = SCStreamConfiguration()
        configuration.capturesAudio = true
        configuration.sampleRate = 16_000
        configuration.channelCount = 1
        configuration.excludesCurrentProcessAudio = true
        configuration.captureMicrophone = mixed
        configuration.width = 2
        configuration.height = 2
        configuration.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        configuration.queueDepth = 3

        let mixer = AudioMixer(mixed: mixed, sumMixed: sumMixed)
        let systemOutput = AudioOutput(mixer: mixer, microphone: false)
        let stream = SCStream(filter: filter, configuration: configuration, delegate: self)
        try stream.addStreamOutput(
            systemOutput,
            type: .audio,
            sampleHandlerQueue: DispatchQueue(label: "qwen.caption.system-audio")
        )
        outputs.append(systemOutput)
        if mixed {
            let microphoneOutput = AudioOutput(mixer: mixer, microphone: true)
            try stream.addStreamOutput(
                microphoneOutput,
                type: .microphone,
                sampleHandlerQueue: DispatchQueue(label: "qwen.caption.microphone")
            )
            outputs.append(microphoneOutput)
        }
        self.stream = stream
        try await stream.startCapture()
        FileHandle.standardError.write(Data("READY\n".utf8))
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        FileHandle.standardError.write(Data("CAPTURE_ERROR: \(error.localizedDescription)\n".utf8))
        exit(3)
    }
}

let mixed = CommandLine.arguments.dropFirst().first == "mixed"
let sumMixed = CommandLine.arguments.dropFirst(2).first == "sum"
private let runner = CaptureRunner()
signal(SIGINT) { _ in exit(0) }
signal(SIGTERM) { _ in exit(0) }
Task {
    do {
        try await runner.start(mixed: mixed, sumMixed: sumMixed)
    } catch {
        FileHandle.standardError.write(Data("START_ERROR: \(error.localizedDescription)\n".utf8))
        exit(2)
    }
}
RunLoop.main.run()
