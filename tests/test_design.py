from PIL import ImageChops

from freelancer.design import render_design


def test_carousel_renders_eyebrow_and_cta():
    plain = render_design("0 to 120k in 11 months", "The five decisions", template="carousel")
    decorated = render_design(
        "0 to 120k in 11 months", "The five decisions", template="carousel",
        eyebrow="LinkedIn carousel", cta="Swipe",
    )
    assert ImageChops.difference(plain.convert("RGB"), decorated.convert("RGB")).getbbox() is not None
