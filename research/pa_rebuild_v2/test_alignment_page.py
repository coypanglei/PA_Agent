"""Check local comparison page content and source-image links, no browser claim."""
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
import unittest

HERE=Path(__file__).resolve().parent

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__();self.cards=0;self.images=[];self.search=False
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=="article":self.cards+=1
        if tag=="img":self.images.append(attrs.get("src",""))
        if tag=="input" and attrs.get("id")=="search":self.search=True

class PageTests(unittest.TestCase):
    def test_comparison_sources_and_search_controls(self):
        path=HERE/"screenshot_alignment.html"
        parser=PageParser();parser.feed(path.read_text(encoding="utf-8"))
        self.assertEqual(parser.cards,462)
        self.assertEqual(len(parser.images),924)
        self.assertTrue(parser.search)
        for source in parser.images:
            self.assertTrue((HERE/unquote(source)).is_file(),source)

if __name__=="__main__":unittest.main()
