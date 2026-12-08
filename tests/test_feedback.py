"""頁尾「意見回饋與功能許願」按鈕：三個工具共用同一份表單。"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FEEDBACK = ("意見回饋與功能許願", "https://forms.gle/6ZztwHHDLfdjYsfz5")


def test_footer_has_feedback_button(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.chdir(ROOT)
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.run()
    assert not at.exception
    buttons = {b.proto.label: b.proto.url for b in at.get("link_button")}
    assert buttons.get(FEEDBACK[0]) == FEEDBACK[1]
