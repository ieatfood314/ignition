import unittest

from tests import _path  # noqa: F401
from screen import browser_url


class State:
    def __init__(self, active):
        self.active = active

    def contains(self, state):
        return state == FakeAtspi.STATE_ACTIVE and self.active


class Node:
    def __init__(self, role=None, name="", children=(), pid=0, active=False, url="", text=""):
        self.role = role
        self.name = name
        self.children = list(children)
        self.pid = pid
        self.active = active
        self.url = url
        self.text = text
        self.childCount = len(self.children)

    def getChildAtIndex(self, index):
        return self.children[index]

    def get_process_id(self):
        return self.pid

    def getRole(self):
        return self.role

    def getState(self):
        return State(self.active)

    def queryDocument(self):
        return self

    def getAttributeValue(self, name):
        return self.url if name == "DocURL" else ""

    def queryText(self):
        return self

    def getText(self, start, end):
        return self.text


class FakeAtspi:
    ROLE_DOCUMENT_WEB = 1
    ROLE_DOCUMENT_FRAME = 2
    ROLE_ENTRY = 3
    ROLE_TEXT = 4
    ROLE_WINDOW = 5
    STATE_ACTIVE = 6


def document(url="", name="", active=False):
    return Node(FakeAtspi.ROLE_DOCUMENT_WEB, name, active=active, url=url)


def window(caption, children, active=False):
    return Node(FakeAtspi.ROLE_WINDOW, caption, children, active=active)


def desktop(windows, pid=42):
    app = Node(children=windows, pid=pid)
    return Node(children=[Node(children=[], pid=7), app])


class BrowserURLTest(unittest.TestCase):
    def host(self, tree, caption="Page — Zen Browser", pid=42):
        return browser_url.active_host(tree, FakeAtspi, pid, caption)

    def test_loaded_document_url_wins_over_title_and_address_bar(self):
        address = Node(FakeAtspi.ROLE_ENTRY, "Address and search bar", text="https://example.com/typed")
        tree = desktop([window("A Reddit post — Zen Browser", [address, document(
            "https://www.reddit.com/r/linux/comments/abc/a_post/")], active=True)])
        self.assertEqual(self.host(tree, "A Reddit post — Zen Browser"), "reddit.com")

    def test_onshape_address_bar_is_a_fallback_when_docurl_is_absent(self):
        address = Node(FakeAtspi.ROLE_ENTRY, "Address and search bar",
                       text="cad.onshape.com/documents/abc/w/def/e/ghi")
        tree = desktop([window("Brackets and braces v17 — Zen Browser", [address, document()], active=True)])
        self.assertEqual(self.host(tree, "Brackets and braces v17"), "cad.onshape.com")

    def test_active_window_not_a_background_tab_supplies_the_url(self):
        tree = desktop([
            window("Background — Zen Browser", [document("https://youtube.com/watch?v=abc")]),
            window("Front — Zen Browser", [document("https://old.reddit.com/r/all")], active=True),
        ])
        self.assertEqual(self.host(tree, "Front — Zen Browser"), "old.reddit.com")

    def test_page_fields_and_links_are_not_address_bar_urls(self):
        search = Node(FakeAtspi.ROLE_ENTRY, "Search Reddit", text="https://example.com/not-the-browser-address")
        tree = desktop([window("Page — Zen Browser", [search, document()], active=True)])
        self.assertEqual(self.host(tree), "")

    def test_a_background_document_does_not_hide_the_page_in_the_window_title(self):
        tree = desktop([window("Reddit — Zen Browser", [
            document("https://duckduckgo.com", "DuckDuckGo"),
            document("https://www.reddit.com/r/all", "Reddit"),
        ], active=True)])
        self.assertEqual(self.host(tree, "Reddit — Zen Browser"), "reddit.com")

    def test_the_focused_document_wins_when_titles_do_not_identify_it(self):
        tree = desktop([window("Page — Zen Browser", [
            document("https://duckduckgo.com"),
            document("https://old.reddit.com/r/all", active=True),
        ], active=True)])
        self.assertEqual(self.host(tree), "old.reddit.com")

    def test_an_unread_counter_does_not_hide_the_matching_document(self):
        tree = desktop([window("(3) Reddit — Zen Browser", [
            document("https://duckduckgo.com", "DuckDuckGo"),
            document("https://www.reddit.com/r/all", "(3) Reddit"),
        ], active=True)])
        self.assertEqual(self.host(tree, "(3) Reddit — Zen Browser"), "reddit.com")

    def test_a_focused_document_outranks_a_stale_window_title(self):
        tree = desktop([window("DuckDuckGo — Zen Browser", [
            document("https://duckduckgo.com", "DuckDuckGo"),
            document("https://old.reddit.com/r/all", "Reddit", active=True),
        ], active=True)])
        self.assertEqual(self.host(tree, "DuckDuckGo — Zen Browser"), "old.reddit.com")

    def test_ambiguous_documents_fall_back_to_the_address_bar_not_the_first_tab(self):
        address = Node(FakeAtspi.ROLE_ENTRY, "Address and search bar", text="https://www.reddit.com/r/all")
        tree = desktop([window("Page — Zen Browser", [
            address, document("https://duckduckgo.com"), document("https://old.reddit.com/r/all"),
        ], active=True)])
        self.assertEqual(self.host(tree), "reddit.com")

    def test_another_process_or_ambiguous_window_gives_no_site(self):
        tree = desktop([window("One — Zen Browser", [document("https://reddit.com")]),
                        window("Two — Zen Browser", [document("https://onshape.com")])])
        self.assertEqual(self.host(tree, "No matching caption"), "")
        self.assertEqual(self.host(tree, pid=99), "")


if __name__ == "__main__":
    unittest.main()
