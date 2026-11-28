from pathlib import Path

from samicontent.prompt import build_messages
from samicontent.schemas import ExtractedPage
from samicontent.skill import load_skill

PAGE = ExtractedPage(url=None, title="", text="Диван Оксфорд, каркас бук.", specs={})
REPO_SKILL = Path(__file__).parent.parent / "skills" / "seo-product-copy" / "SKILL.md"


def test_load_skill_strips_frontmatter(tmp_path):
    p = tmp_path / "SKILL.md"
    p.write_text("---\nname: x\ndescription: y\n---\n\n# Правила\nТекст\n", encoding="utf-8")
    assert load_skill(p) == "# Правила\nТекст"


def test_load_skill_without_frontmatter(tmp_path):
    p = tmp_path / "SKILL.md"
    p.write_text("# Правила\n", encoding="utf-8")
    assert load_skill(p) == "# Правила"


def test_repo_skill_loads_and_has_core_sections():
    body = load_skill(REPO_SKILL)
    assert not body.startswith("---")
    for section in ("## Варіанти однієї моделі", "## Заборонено", "## Самоперевірка"):
        assert section in body


def test_build_messages_without_skill_unchanged(sample_request):
    assert build_messages(sample_request, PAGE, [], skill=None) == build_messages(sample_request, PAGE, [])


def test_skill_appended_to_system_only(sample_request):
    plain = build_messages(sample_request, PAGE, [])
    with_skill = build_messages(sample_request, PAGE, [], skill="# Правила\nБез штампів.")
    assert with_skill[0]["content"].startswith(plain[0]["content"])
    assert with_skill[0]["content"].endswith("Правила SEO-тексту\n\n# Правила\nБез штампів.")
    assert with_skill[1:] == plain[1:]
