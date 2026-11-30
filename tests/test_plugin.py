"""The Claude Code plugin: the marketplace manifest, the plugin manifest and the bootstrap skill's link to the kit skill."""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'installer'))
import update  # noqa: E402


def frontmatter(path):
    text = open(path, encoding='utf-8').read()
    m = re.match(r'---\n(.*?)\n---\n', text, re.S)
    return dict(re.findall(r'^([\w-]+): (.*)$', m.group(1), re.M)), text


class PluginTests(unittest.TestCase):
    def test_marketplace_points_to_the_plugin(self):
        market = json.load(open(os.path.join(ROOT, '.claude-plugin', 'marketplace.json'), encoding='utf-8'))
        [entry] = market['plugins']
        plugin_dir = os.path.normpath(os.path.join(ROOT, entry['source']))
        manifest = json.load(open(os.path.join(plugin_dir, '.claude-plugin', 'plugin.json'), encoding='utf-8'))
        self.assertEqual(entry['name'], manifest['name'])
        self.assertNotIn('version', manifest, 'no version: each commit reaches the users')
        self.assertEqual((update.PLUGIN, update.MARKETPLACE), (f"{entry['name']}@{market['name']}", market['name']), 'the plugin an update refreshes')

    def test_bootstrap_follows_the_kit_skill(self):
        meta, text = frontmatter(os.path.join(ROOT, 'plugin', 'skills', 'install', 'SKILL.md'))
        kit_meta, _ = frontmatter(os.path.join(ROOT, '.claude', 'skills', 'install-control-tower', 'SKILL.md'))
        self.assertEqual(meta['name'], 'install')
        self.assertEqual(meta['argument-hint'], kit_meta['argument-hint'])
        self.assertIn('<kit>/.claude/skills/install-control-tower/SKILL.md', text)
        for needle in ('no other host, owner, repository name or path', 'never delete, move or overwrite', '"Cancel"',
                       'not a linked worktree', '--path-format=absolute --git-dir --git-common-dir', '--show-toplevel'):
            self.assertIn(needle, text)
        self.assertIsNone(re.search(r'[àâäçéèêëîïôöùûüÿœ]', text, re.I), 'English only')


if __name__ == '__main__':
    unittest.main()
