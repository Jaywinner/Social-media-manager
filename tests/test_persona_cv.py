from freelancer.cv import render_markdown_to_html, save_cv_bundle
from freelancer.models import Job
from freelancer.persona import (
    load_base_cv,
    load_persona,
    load_voice,
    render_master_cv,
    tailor_cv,
    write_cover_letter,
)
from tests.conftest import route_llm


def test_load_persona(settings):
    p = load_persona(settings.persona_dir)
    assert p.name
    assert p.skills
    assert p.experience


def test_profile_path_prefers_live_data(settings):
    live = settings.data_dir / "profile.yaml"
    live.write_text("name: Live User\nheadline: Tester\n")
    assert settings.profile_path == live
    assert load_persona(settings.profile_path).name == "Live User"


def test_master_cv(settings):
    p = load_persona(settings.persona_dir)
    md = render_master_cv(p)
    assert p.name in md
    assert "## Experience" in md


def test_tailor_and_cover(settings, fake_llm_factory):
    fake = fake_llm_factory(route_llm)
    p = load_persona(settings.persona_dir)
    base = load_base_cv(settings.persona_dir)
    voice = load_voice(settings.persona_dir)
    job = Job(title="Social Media Manager", company="Acme", description="Need SMM")

    md = tailor_cv(fake, p, base, job)
    assert "Tailored" in md
    cover = write_cover_letter(fake, p, voice, job)
    assert "Maya" in cover or "Hi" in cover


def test_save_cv_bundle(settings):
    job = Job(title="Social Media Manager", company="Acme")
    bundle = save_cv_bundle(settings, job, "# Maya\n\n## Summary\nGreat.\n\n- bullet one\n")
    assert bundle.md_path.exists()
    assert bundle.html_path.exists()
    assert bundle.pdf_path.exists()
    assert bundle.pdf_path.stat().st_size > 500
    assert "Maya" in bundle.md_path.read_text()


def test_html_render():
    html = render_markdown_to_html("# Title\n\n**bold** text", title="CV")
    assert "<h1>Title</h1>" in html
    assert "<strong>bold</strong>" in html


def test_design_handle_is_shortened_and_fits(settings):
    from freelancer.design import BrandKit, _display_handle, save_design

    assert _display_handle("https://mayaokonkwo.example.com/") == "mayaokonkwo.example.com"
    assert _display_handle("@maya") == "@maya"
    meta = save_design(
        settings,
        headline="Test headline",
        brand=BrandKit(handle="https://mayaokonkwo.example.com/"),
        template="carousel",
        size="square",
        slide=(1, 3),
    )
    assert meta["width"] == 1080
    assert meta["path"]
