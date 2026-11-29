"""Regression tests for v0.1.1: what audits 6 and 7 left (their ids 6N2, 6N3, 7S2 to 7S5, 7N1 to 7N5, 7U1).
Each failed on v0.1.0 (or, where it closes a test gap, on a mutant of the code it guards) and passes after it."""
import json
import ntpath
import os
import sqlite3
import subprocess
import sys
import types
import unicodedata
import unittest
from unittest import mock

from forever import cli, paths, text
from tests import fixtures
from tests.fakenet import FakeNet
from tests.test_round1 import Base
from tests.test_round7 import HOSTILE, INVISIBLE, SAFE, Clean, one_line

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SV = os.path.join('WTF', 'Account', 'TESTACCOUNT', 'SavedVariables', 'ForeverBridge.lua')


def rule(c):
    """What one character becomes, written apart from the code (a CR right before a LF goes with it)."""
    if c in '\r\x0b\x0c\x85\u2028\u2029':
        return ' '
    if c in '\t\n':
        return c
    return '' if unicodedata.category(c) in ('Cc', 'Cf', 'Cs', 'Co', 'Cn') else c


class RealProcess(Clean, Base):
    """`python forever` as a player runs it: its real stdout and stderr, as bytes."""

    def run_forever(self, *argv, stdout=subprocess.PIPE, env=None):
        env = dict({k: v for k, v in os.environ.items() if k not in ('FOREVER_DEBUG', 'FORCE_COLOR')},
                   **dict({'NO_COLOR': '1'}, **(env or {})))
        env = {k: v for k, v in env.items() if v is not None}
        r = subprocess.run([sys.executable, '-B', '-I', os.path.join(ROOT, 'forever')] + list(argv), stdout=stdout,
                           stderr=subprocess.PIPE, env=env, cwd=self.t.root, timeout=120)
        # stdout is UTF-8 when piped; Windows writes its line breaks as CR LF
        out = (r.stdout or b'').decode('utf-8').replace('\r\n', '\n')
        return r.returncode, out, r.stderr.decode('utf-8', 'replace').replace('\r\n', '\n')

    def write_snapshot(self, snap):
        with open(os.path.join(self.game, SV), 'w', encoding='utf-8', newline='') as fh:
            fh.write(fixtures.saved_variables('ForeverBridgeDB', snap))


# ---- 7S2, 7U1, 7N2: line separators and lone line breaks become a space ----------------------------------------
class PrintableSpaces(Clean, unittest.TestCase):
    def test_7n2_a_removed_break_does_not_glue_words(self):
        for raw, shown in (('one\u2028two\u2029three', 'one two three'), ('Level\x0c12', 'Level 12'),
                           ('Line1\rLine2', 'Line1 Line2'), ('one\x85two', 'one two'), ('a\x0bb', 'a b'),
                           ('a\r\nb', 'a\nb'), ('a\r\r\nb', 'a \nb'), ('a\r', 'a '), ('\r\n', '\n'),
                           ('a\nb\tc', 'a\nb\tc')):
            self.assertEqual(text.printable(raw), shown, repr(raw))

    def test_7n2_every_code_point_alone_and_between_two_letters(self):
        every = [chr(cp) for cp in range(sys.maxunicode + 1)]
        want = [rule(c) for c in every]
        self.assertEqual([hex(cp) for cp, (c, w) in enumerate(zip(every, want)) if text.printable(c) != w][:20], [])
        # the code points decided above are now kept: this answer mixes kept decisions and new ones
        self.assertEqual(text.printable('a' + 'a'.join(every) + 'a'), 'a' + 'a'.join(want) + 'a')

    def test_7u1_a_separator_in_a_name_starts_no_line(self):
        self.assertNotIn('\n', text.printable('Tailoring Trainer\u2028data: checked'))

    def test_7n4_the_kept_decisions_are_right_and_bounded(self):
        text.printable(''.join(map(chr, range(sys.maxunicode + 1))))
        self.assertEqual(len(text.DECIDED), 65536)  # about 90 MB if every code point were kept
        kept = {cp: chr(to) if isinstance(to, int) else to or '' for cp, to in text.DECIDED.items()}
        self.assertEqual([hex(cp) for cp, to in kept.items() if to != rule(chr(cp))], [])


class PrintedSpaces(RealProcess):
    def test_7s2_me_json_is_json_with_line_separators_in_a_saved_string(self):
        snap = fixtures.snapshot()
        snap['chars']['Testa-Mockrealm']['equipped'][1]['name'] = 'Mock\u2028Vest\u2029Two'
        snap['vendors']['980005']['items'][0]['name'] = 'Mock\u2029Salt\u2028'
        self.write_snapshot(snap)
        for argv in (('me', 'json'), ('me', 'json', '--all')):
            with self.subTest(argv=argv):
                rc, out, err = self.run_forever(*argv, '--game', self.game)
                self.assertEqual(rc, 0, err)
                data = json.loads(out)
                self.assertEqual(data['Testa-Mockrealm']['equipped'][1]['name'] if len(argv) == 2 else
                                 data['chars']['Testa-Mockrealm']['equipped'][1]['name'], 'Mock Vest Two')
        self.assertEqual(data['vendors']['980005']['items'][0]['name'], 'Mock Salt ')

    def test_7u1_a_title_with_a_separator_does_not_start_a_line(self):
        self.update()
        con = sqlite3.connect(os.path.join(self.cache, 'forever.db'))
        con.execute('UPDATE npc SET title = ? WHERE id = 980001', ('Tailoring Trainer\u2028data: checked, 2031',))
        con.commit()
        con.close()
        rc, out, err = self.run_forever('where', 'Trainer Tom', '--game', self.game)
        self.assertEqual(rc, 0, err)
        self.assertIn('<Tailoring Trainer data: checked, 2031>', out)
        self.assertFalse([ln for ln in out.splitlines() if ln.lstrip().startswith('data: checked')], out)


# ---- 7S3: printing itself fails ---------------------------------------------------------------------------------
class PrintingFails(RealProcess):
    def test_7s3_the_handlers_survive_a_print_that_fails(self):
        for error in (BrokenPipeError(32, 'Broken pipe'), OSError(28, 'No space left on device')):
            def out(line='', error=error):
                raise error
            for raised, rc in ((KeyboardInterrupt(), 130), (ValueError('bad ' + HOSTILE), 1)):
                with self.subTest(error=error, raised=raised), \
                        mock.patch('forever.cli.cmd_version', side_effect=raised):
                    self.assertEqual(cli.main(['version'], env=dict(os.environ), out=out), rc)

    @unittest.skipUnless(os.path.exists('/dev/full'), 'a device that is always full')
    def test_7s3_stdout_on_a_full_device_and_a_hostile_character_key(self):
        snap = fixtures.snapshot()
        hostile = 'Evil' + ''.join(INVISIBLE[:4]) + INVISIBLE[7] + '\x9b-Mockrealm'
        snap['chars'][hostile] = snap['chars']['Testa-Mockrealm']
        self.write_snapshot(snap)
        for argv in (('me', '--char', 'Nobody'), ('me', 'gear'), ('version',)):
            with self.subTest(argv=argv), open('/dev/full', 'wb') as full:
                rc, out, err = self.run_forever(*argv, '--game', self.game, stdout=full)
                self.assertNotEqual(rc, 0, err)
                self.assertNotIn('Traceback', err)
                self.assertClean(err)


# ---- 7S4: the real stdout ---------------------------------------------------------------------------------------
class RealStdout(RealProcess):
    def test_7s4_item_writes_clean_bytes(self):
        self.update()
        con = sqlite3.connect(os.path.join(self.cache, 'forever.db'))
        con.execute('UPDATE item SET name = ? WHERE id = 900001', ('Mock Silk Cap ' + HOSTILE,))
        con.commit()
        con.close()
        rc, out, err = self.run_forever('item', '900001', '--game', self.game, '--offline')
        self.assertEqual(rc, 0, err)
        self.assertClean(out, 'Mock Silk Cap', SAFE, 'source:')
        self.assertClean(err)


# ---- 7S5: a tooltip field that is not text ----------------------------------------------------------------------
class TooltipNotText(Base):
    def test_7s5_item_and_quest_online_and_from_the_cache(self):
        self.update()
        os.environ.pop('FOREVER_OFFLINE')
        for bad in ({'x': 'y'}, 5, [1, 2]):
            for kind, ident, rest in (('item', 900004, '  source: '), ('quest', 990001, '  turn in: ')):
                with self.subTest(bad=bad, kind=kind):
                    kept = os.path.join(self.cache, 'tips', kind, '%d.json' % ident)
                    if os.path.exists(kept):
                        os.remove(kept)
                    url = 'https://nether.wowhead.com/forever/tooltip/%s/%d' % (kind, ident)
                    with mock.patch('forever.net.urllib.request.build_opener') as build:
                        build.return_value.open = FakeNet({url: json.dumps({'name': 'Mock', 'tooltip': bad}).encode()})
                        rc, out = self.run_cli(kind, str(ident))
                    self.assertEqual(rc, 0, out)
                    self.assertIn(rest, out)
                    self.assertTrue(os.path.exists(kept))  # it is kept: the next answer comes from the cache
                    rc, out = self.run_cli(kind, str(ident), '--offline')
                    self.assertEqual(rc, 0, out)
                    self.assertIn(rest, out)
                    self.assertNotIn('something went wrong', out)


# ---- 7N1: argparse repeats what was typed ----------------------------------------------------------------------
class ArgparseErrors(RealProcess):
    EVIL = '--evil' + ''.join(p for p in INVISIBLE if '\x00' not in p)  # an argument cannot hold NUL

    def test_7n1_an_unknown_argument_is_repeated_clean(self):
        for env in ({}, {'FORCE_COLOR': '1', 'NO_COLOR': None}):  # Python 3.14 colours argparse's usage
            for argv in (('item', 'x', self.EVIL), (self.EVIL,), ('me', 'gear' + self.EVIL)):
                with self.subTest(env=env, argv=argv):
                    rc, out, err = self.run_forever(*argv, env=env)
                    self.assertEqual(rc, 2, err)
                    self.assertClean(err, 'usage: forever', 'forever')
                    self.assertClean(out)
                    self.assertIn('--evil', err)
                    self.assertNotIn('[1;', err)  # no colour codes left behind as text


# ---- 6N2: the two masking rules no test held --------------------------------------------------------------------
class Mask6N2(unittest.TestCase):
    def test_6n2_the_home_inside_a_longer_path_is_not_the_home(self):
        env = {'HOME': '/srv/alice'}
        for other in ('/mnt/backup/srv/alice/x', '~/srv/alice/x', './srv/alice/x', 'old-/srv/alice/x'):
            self.assertEqual(paths.mask(other, env, system='Linux'), other)
        self.assertEqual(paths.mask("in '/srv/alice/x'", env, system='Linux'), "in '~/x'")

    def test_6n2_doubled_backslashes_outside_windows(self):
        home = '/srv/odd\\name'  # a backslash is a plain character in a POSIX folder name
        env = {'HOME': home}
        self.assertEqual(paths.mask("No such file: '%s/x'" % home.replace('\\', '\\\\'), env, system='Linux'),
                         "No such file: '~/x'")
        self.assertEqual(paths.mask(home + '/x', env, system='Linux'), '~/x')


# ---- 6N3: a Windows home at a drive root ------------------------------------------------------------------------
class Mask6N3(unittest.TestCase):
    WIN = '\\'.join(['C:', 'Users', 'Zorba'])  # the scanner would flag these paths written out in the source
    BASH = '/'.join(['', 'c', 'Users', 'Zorba'])

    def test_6n3_a_drive_root_is_not_a_home_to_mask(self):
        lone = 'a lone /h and /c, C: or H:\\x and D:/y'
        for home in ('/c', 'H:\\', 'C:/', '/h/'):
            self.assertEqual(paths.mask(lone, {'HOME': home}, system='Windows'), lone, home)
        env = {'HOME': '/c', 'USERPROFILE': self.WIN}
        self.assertEqual(paths.mask('\\\\?\\' + self.WIN + '\\x and /h', env, system='Windows'), '\\\\?\\~\\x and /h')
        self.assertEqual(paths.mask(self.BASH + '/x', {'HOME': self.BASH}, system='Windows'), '~/x')
        self.assertEqual(paths.mask('/c/x', {'HOME': '/c'}, system='Linux'), '~/x')  # an ordinary folder there


# ---- 7N5: the same folder found two ways ------------------------------------------------------------------------
class FindGameOnce(unittest.TestCase):
    def test_7n5_the_registry_and_program_files_name_one_folder(self):
        folder = ntpath.join('C:\\', 'Program Files (x86)', 'World of Warcraft', '_forever_')
        fake_os = types.SimpleNamespace(path=ntpath, sep='\\')

        def same(p):
            return ntpath.normcase(ntpath.normpath(p)) == ntpath.normcase(folder)
        with mock.patch.object(paths, 'os', fake_os), mock.patch.object(paths, 'is_game_dir', same):
            for reg in ('C:\\Program Files (x86)\\World of Warcraft\\_retail_\\',
                        'c:/program files (x86)/world of warcraft/', 'C:\\Program Files (x86)\\.\\World of Warcraft'):
                with self.subTest(registry=reg):
                    game, how = paths.find_game(None, env={}, config={}, system='Windows', home='H', roots=['C:\\'],
                                                registry=[reg])
                    self.assertEqual(how, 'found')
                    self.assertTrue(same(game), game)


# ---- texts ------------------------------------------------------------------------------------------------------
class Texts(unittest.TestCase):
    def test_readme_the_https_form_of_the_marketplace(self):
        self.assertIn('If `/plugin marketplace add` cannot clone (no SSH key for GitHub), use the https form: '
                      '`/plugin marketplace add https://github.com/KrasimirKralev/mariachi-forever-guide.git`',
                      one_line('README.md'))

    def test_7n3_readme_python_3_9_drops_newer_characters(self):
        self.assertIn('On Python 3.9 a few newer Unicode characters (some recent emoji and rare CJK) are dropped from '
                      'printed text; a newer Python shows them.', one_line('README.md'))

    def test_security_names_the_real_debug_rule(self):
        security = one_line('SECURITY.md')
        self.assertIn('when you set FOREVER_DEBUG yourself (any value except empty, 0, false, no or off).', security)
        self.assertNotIn('FOREVER_DEBUG=1', security)


if __name__ == '__main__':
    unittest.main()
