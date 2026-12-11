from freelancer.websearch import parse_google_news_rss

SAMPLE = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>Story one</title>
    <link>https://example.com/1</link>
    <description>&lt;p&gt;Hello &amp; welcome&lt;/p&gt;</description>
  </item>
  <item>
    <title>Story two</title>
    <link>https://example.com/2</link>
    <description>Second story</description>
  </item>
</channel></rss>"""


def test_parse_google_news_rss():
    results = parse_google_news_rss(SAMPLE, limit=1)
    assert len(results) == 1
    assert results[0].title == "Story one"
    assert results[0].url == "https://example.com/1"
    assert "Hello & welcome" in results[0].content


def test_parse_bad_xml_returns_empty():
    assert parse_google_news_rss(b"not xml") == []
