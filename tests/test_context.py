from argparse import Namespace

from qwen_caption.cli import _load_context


def test_load_context_combines_direct_terms_and_multiple_files(tmp_path):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("데이터브릭스\n레이크하우스\n", encoding="utf-8")
    second.write_text("Genie Space\nKubernetes\n", encoding="utf-8")
    args = Namespace(
        context="직접 용어",
        context_file=[first, second],
    )
    assert _load_context(args) == "직접 용어 데이터브릭스\n레이크하우스 Genie Space\nKubernetes"
