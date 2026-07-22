import os
import sys
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib import colors

def build_pdf(filename):
    font_path = "/System/Library/Fonts/Supplemental/AppleGothic.ttf"
    if not os.path.exists(font_path):
        font_path = "/System/Library/Fonts/AppleGothic.ttf"
    
    pdfmetrics.registerFont(TTFont("AppleGothic", font_path))
    
    # 여백 조절하여 깔끔한 2페이지 사용자 안내서 레이아웃 구성
    doc = SimpleDocTemplate(
        filename,
        pagesize=A4,
        rightMargin=40,
        leftMargin=40,
        topMargin=40,
        bottomMargin=40
    )
    
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle(
        name="PDFTitle",
        fontName="AppleGothic",
        fontSize=22,
        leading=28,
        alignment=1, # Center
        textColor=colors.HexColor("#1A365D"),
        spaceAfter=15
    )
    
    subtitle_style = ParagraphStyle(
        name="PDFSubtitle",
        fontName="AppleGothic",
        fontSize=11,
        leading=15,
        alignment=1, # Center
        textColor=colors.HexColor("#4A5568"),
        spaceAfter=25
    )
    
    h1_style = ParagraphStyle(
        name="PDFH1",
        fontName="AppleGothic",
        fontSize=14,
        leading=20,
        textColor=colors.HexColor("#2B6CB0"),
        spaceBefore=12,
        spaceAfter=8,
        keepWithNext=True
    )

    h2_style = ParagraphStyle(
        name="PDFH2",
        fontName="AppleGothic",
        fontSize=11,
        leading=16,
        textColor=colors.HexColor("#2C5282"),
        spaceBefore=8,
        spaceAfter=4,
        keepWithNext=True
    )
    
    body_style = ParagraphStyle(
        name="PDFBody",
        fontName="AppleGothic",
        fontSize=9.5,
        leading=15,
        textColor=colors.HexColor("#2D3748"),
        spaceAfter=6
    )

    body_bold_style = ParagraphStyle(
        name="PDFBodyBold",
        fontName="AppleGothic",
        fontSize=9.5,
        leading=15,
        textColor=colors.HexColor("#1A202C"),
        spaceAfter=6
    )

    bullet_style = ParagraphStyle(
        name="PDFBullet",
        fontName="AppleGothic",
        fontSize=9.5,
        leading=15,
        textColor=colors.HexColor("#2D3748"),
        leftIndent=15,
        firstLineIndent=-10,
        spaceAfter=4
    )

    callout_style = ParagraphStyle(
        name="PDFCallout",
        fontName="AppleGothic",
        fontSize=9,
        leading=13.5,
        textColor=colors.HexColor("#7B341E"),
        leftIndent=10,
        rightMargin=10,
        spaceAfter=4
    )
    
    story = []
    
    # --- PAGE 1 ---
    story.append(Paragraph("Qwen Caption 간편 사용 안내서", title_style))
    story.append(Paragraph("쉽고 빠르게 자막을 켜고 회의록을 작성하는 방법", subtitle_style))
    
    # 시작하기 전 필수 체크
    story.append(Paragraph("1. 처음 실행할 때 준비 사항", h1_style))
    story.append(Paragraph("• <b>초기 준비 시간</b>: 프로그램을 처음 실행하고 [자막 시작]을 누르면 필요한 AI 모델(약 3.4GB)을 최초 1회 다운로드합니다. 네트워크 상태에 따라 수 분이 걸릴 수 있으며, 두 번째 실행부터는 기다림 없이 즉시 켜집니다.", bullet_style))
    story.append(Paragraph("• <b>컴퓨터 소리 녹음 권한 허용</b>: Mac 내부 소리를 인식하기 위해서는 시스템 권한 승인이 필수입니다. 에러 메시지가 뜨는 경우 [시스템 설정 -> 개인정보 보호 및 보안 -> 화면 및 시스템 오디오 녹음] 메뉴에서 <b>Qwen Caption</b> 옆의 스위치를 켜주세요.", bullet_style))
    story.append(Spacer(1, 8))
    
    # 소리 입력 및 장치 설정
    story.append(Paragraph("2. 내 목소리와 컴퓨터 소리 입력하기", h1_style))
    story.append(Paragraph("제어판의 <b>소리 입력</b> 라디오 버튼을 통해 자막을 만들 소리를 선택합니다.", body_style))
    story.append(Paragraph("• <b>마이크</b>: 사용자의 마이크나 에어팟을 통해 내 목소리만 자막으로 만듭니다.", bullet_style))
    story.append(Paragraph("• <b>Mac 내부 소리</b>: 유튜브 영상이나 화상 회의(Zoom, Meet 등) 상대방의 목소리만 자막으로 만듭니다.", bullet_style))
    story.append(Paragraph("• <b>내부 소리 + 마이크</b>: 온라인 회의 시 내 목소리와 상대방의 대화를 함께 섞어서 자막으로 기록합니다.", bullet_style))
    story.append(Paragraph("• <b>마이크 장치</b>: 여러 개의 마이크가 연결되어 있을 때, 자막으로 만들 마이크 장치를 직접 선택할 수 있습니다.", bullet_style))
    story.append(Spacer(1, 8))
    
    # 품질 및 속도 모드 안내
    story.append(Paragraph("3. 내 상황에 맞는 자막 속도 선택하기", h1_style))
    story.append(Paragraph("상황에 따라 알맞은 품질 모드를 선택하여 사용하세요.", body_style))
    
    data = [
        [Paragraph("<b>추천 모드</b>", body_bold_style), Paragraph("<b>자막이 표시되는 방식</b>", body_bold_style), Paragraph("<b>이럴 때 사용하세요</b>", body_bold_style)],
        [
            Paragraph("<b>빠른 자막 (Fast)</b>", body_style), 
            Paragraph("말소리가 나오자마자 단어 단위로 즉시 화면에 자막이 노출됩니다.", body_style), 
            Paragraph("실시간으로 대화 흐름을 바로 보면서 빠른 소통이 필요할 때 사용합니다.", body_style)
        ],
        [
            Paragraph("<b>균형 (Balanced)</b>", body_style), 
            Paragraph("말하는 동안 글자가 보이며, 말이 끝나는 타이밍에 맞춤법이 정돈됩니다.", body_style), 
            Paragraph("일반적인 회의나 대화 시 글자가 부드럽게 보이면서도 적정 품질을 얻고 싶을 때 사용합니다.", body_style)
        ],
        [
            Paragraph("<b>최고 품질 (Max)</b>", body_style), 
            Paragraph("한 문장이 완전히 끝날 때까지 기다렸다가 가장 정확하게 변환하여 보여줍니다.", body_style), 
            Paragraph("자막 창을 바로 보기보다, 나중에 완성도 높은 회의록 텍스트 파일을 만들 때 추천합니다.", body_style)
        ]
    ]
    
    t = Table(data, colWidths=[110, 190, 220])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#F7FAFC")),
        ('ALIGN', (0,0), (-1,-1), 'LEFT'),
        ('BOTTOMPADDING', (0,0), (-1,-1), 6),
        ('TOPPADDING', (0,0), (-1,-1), 6),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor("#E2E8F0")),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
    ]))
    story.append(t)
    
    # 2페이지로 이동
    story.append(PageBreak())
    
    # --- PAGE 2 ---
    # 영어 단어 및 특수 용어 교정
    story.append(Paragraph("4. 이름이나 영어 단어가 엉뚱하게 나올 때 해결법", h1_style))
    story.append(Paragraph("프로젝트 명칭, 전문 IT 용어, 사람 이름처럼 AI가 알아듣기 어려운 고유명사를 바르게 교정하는 기능입니다.", body_style))
    story.append(Paragraph("• <b>빠른 문맥 힌트</b>: 설정 창 중간에 있는 입력란에 자주 쓰는 단어를 <code>데이터브릭스, 쿠버네티스, GraphRAG</code> 처럼 쉼표로 적어두면 해당 단어들을 정확하게 받아 적기 시작합니다.", bullet_style))
    story.append(Paragraph("• <b>사전 텍스트 파일 (.txt) 등록</b>: 기억해 둘 단어들이 많다면, 메모장에 단어를 한 줄에 하나씩 적어둔 뒤 제어판의 [사전] 탭에서 등록해 두면 편리합니다.", bullet_style))
    story.append(Spacer(1, 8))
    
    # 회의록 저장 및 화자 분리
    story.append(Paragraph("5. 회의록 저장 및 말한 사람 구분하기", h1_style))
    story.append(Paragraph("• <b>원본 WAV 저장 옵션 선택</b>", h2_style))
    story.append(Paragraph("제어판의 <b>[원본 WAV 저장]</b> 항목을 <b>체크</b>하면 자막을 마칠 때 텍스트 자막 문서(.txt), 상세 정보(.json), 원본 녹음 소리(.wav)가 지정된 회의록 폴더에 저장됩니다. <b>체크를 해제</b>하면 별도 파일을 남기지 않고 가볍게 작동하며 대기 없이 자막이 즉시 종료됩니다.", body_style))
    story.append(Paragraph("• <b>말한 사람(화자) 자동으로 나누기</b>", h2_style))
    story.append(Paragraph("대화 기록에 <code>[화자 1] 내 이름</code>, <code>[화자 2] 상대방 이름</code> 처럼 말한 사람을 분류해 대본을 만드는 기능입니다. 제어판에서 [HF 토큰 설정] 버튼을 눌러 발급 받은 계정 토큰을 한 번 등록해 두면 작동합니다. 설정 내 '최대 화자 수'에 회의에 참가하는 예상 인원을 지정하면 분류 정확도가 한층 더 개선됩니다.", body_style))
    story.append(Spacer(1, 8))
    
    # 자막 창 조절
    story.append(Paragraph("6. 내 모니터에 맞춰 자막 창 꾸미기", h1_style))
    story.append(Paragraph("화면 하단 자막 창의 크기, 투명도, 위치를 자유롭게 조절할 수 있습니다.", body_style))
    story.append(Paragraph("• <b>테마 색상</b>: <code>투명 창</code>(바탕 투명), <code>가장 잘 보이는 노랑/블랙</code>, <code>어두운 창 (다크)</code> 중에서 변경할 수 있습니다.<br/>"
                           "• <b>글자 크기</b>: 화면이 작거나 먼 거리에서 볼 때 조절할 수 있도록 20pt부터 60pt까지 변경 가능합니다.<br/>"
                           "• <b>자막 창 위치 및 크기 조절</b>: 자막 창의 빈 여백을 마우스로 잡고 끌면 모니터 원하는 위치로 이동하며, 자막 창 가장자리 테두리를 끌어당기면 너비와 높이가 조절됩니다.", bullet_style))
    story.append(Spacer(1, 8))
    
    # 긴급 대처 및 팁
    story.append(Paragraph("7. 자주 묻는 질문 및 팁", h1_style))
    story.append(Paragraph("• <b>자막이 중간에 갑자기 멈췄을 때</b>: 정사 처리가 일시 지연되어 버튼이 먹통처럼 보인다면, 제어판 맨 아래의 노란색 <b>⚡ 강제 종료</b> 버튼을 클릭하세요. 대기 없이 즉각 리셋되어 처음 대기 상태로 안전하게 복귀합니다.", bullet_style))
    story.append(Paragraph("• <b>작성된 회의록 파일은 어디에 있나요?</b>: 제어판 최하단의 <b>[회의록 폴더 열기]</b> 버튼을 누르면 작성된 회의 파일과 녹음 파일이 들어있는 내 컴퓨터의 폴더(Documents/Qwen Caption)가 즉시 열립니다.", bullet_style))
    
    doc.build(story)
    print("PDF 사용자 가이드 중심 빌드 성공!")

if __name__ == "__main__":
    target = "dist/Qwen_Caption_User_Manual.pdf"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    build_pdf(target)
