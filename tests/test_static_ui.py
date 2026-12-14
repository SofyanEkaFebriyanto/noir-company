import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


class TestStaticUiContract(unittest.TestCase):
    def setUp(self):
        self.html = read("static/index.html")
        self.css = read("static/style.css")
        self.js = read("static/app.js")

    def test_palette_uses_blue_accent_without_gold(self):
        for text in (self.html, self.css, self.js):
            self.assertNotIn("#e8b84b", text)
            self.assertNotIn("--gold", text)
        self.assertIn("--accent:", self.css)
        self.assertIn("--success:", self.css)
        self.assertIn("--waiting:", self.css)
        self.assertIn("--danger:", self.css)

    def test_operator_shell_has_sidebar_overview_and_search(self):
        self.assertIn('id="sidebar"', self.html)
        self.assertIn('id="overview"', self.html)
        self.assertIn('id="stat-approvals"', self.html)
        self.assertIn('id="stat-tasks"', self.html)
        self.assertIn('id="agent-search"', self.html)
        self.assertIn('aria-current="page"', self.html)

    def test_approvals_lead_before_agents_in_dom(self):
        self.assertLess(self.html.index('id="approvals-section"'),
                        self.html.index('id="agents-section"'))

    def test_existing_ids_preserved(self):
        for el_id in ("login", "login-form", "token", "login-error", "app",
                      "clock", "queue-info", "kill-switch", "logout", "main",
                      "agents", "agents-summary", "approvals", "goals",
                      "exec-allowlist", "exec-active", "exec-history",
                      "tasks", "tasks-summary", "company-brief-form",
                      "company-brief-text", "company-brief-error",
                      "discussion-form", "discussion-topic",
                      "discussion-participants", "discussion-moderator",
                      "discussion-rounds", "discussion-error", "discussions",
                      "threads", "thread-view", "thread-title",
                      "thread-messages", "reply-form", "reply-body",
                      "audit", "brief-to", "brief-title", "brief-body"):
            self.assertIn(f'id="{el_id}"', self.html, el_id)


    def test_hardened_states_and_parallel_fetch(self):
        self.assertIn("Promise.allSettled", self.js)
        self.assertIn('id="status-banner"', self.html)
        self.assertIn('id="refresh-retry"', self.html)
        self.assertIn("skel", self.html)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.css)

    def test_task_cards_clamp_long_text_and_cap_completed(self):
        self.assertIn("clamp-toggle", self.js)
        self.assertIn("show-more-done", self.js)
        self.assertIn("-webkit-line-clamp", self.css)

    def test_asset_references_are_versioned(self):
        self.assertIn('href="/static/style.css?v=', self.html)
        self.assertIn('src="/static/app.js?v=', self.html)

    def test_participants_are_checkboxes_not_multi_select(self):
        self.assertNotIn('id="discussion-participants" multiple', self.html)
        self.assertIn('id="participant-options"', self.html)
        self.assertIn('type="checkbox" name="participant"', self.js)


if __name__ == "__main__":
    unittest.main()
