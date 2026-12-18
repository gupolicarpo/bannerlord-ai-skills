#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-test for bl_query.py: builds a fake game folder in a temp dir and checks every subcommand.
Run: python test_bl_query.py"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bl_query  # noqa: E402

CHECKS = 0


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))


ITEMS = """<?xml version="1.0" encoding="utf-8"?>
<Items>
  <Item id="gloves_a" name="Gloves A" Type="HandArmor">
    <ItemComponent><Armor arm_armor="3"/></ItemComponent>
  </Item>
  <Item id="sword_a" name="Sword A" type="OneHandedWeapon"/>
  <Item id="gloves_b" name="Gloves B" TYPE="HandArmor"/>
</Items>
"""
LORDS = '<?xml version="1.0" encoding="utf-8"?>\n<NPCCharacters>\n<NPCCharacter id="lord_1" name="Ünï"/>\n</NPCCharacters>\n'
BAD = '<Items>\n<Item id="broken_item" Type="HandArmor">\n<Item id="oops">\n</Items>\n'


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="blq_")
        g = cls.game = os.path.join(cls.tmp, "Game")
        b = os.path.join(g, "Modules", "AlphaMod", "bin", "Win64_Shipping_Client")
        dll = b"MZ\x00\x00" + b"Spellbook\x00" + "Zauber".encode("utf-16-le") + b"\x00\x00" + "Spellbook".encode("utf-16-le") \
            + b"\x00SPELLBOOK\x00Spellbook"
        write(os.path.join(b, "AlphaMod.dll"), dll)
        write(os.path.join(b, "0Harmony.dll"), b"MZ Spellbook-in-library")
        write(os.path.join(g, "Modules", "AlphaMod", "ModuleData", "items.xml"), b"\xef\xbb\xbf" + ITEMS.encode("utf-8"))
        write(os.path.join(g, "Modules", "AlphaMod", "ModuleData", "sub", "bad.xml"), BAD)
        write(os.path.join(g, "Modules", "AlphaMod", "SubModule.xml"),
              '<Module><Name value="AlphaMod"/><Version value="v1.2.3"/><DependedModules>'
              '<DependedModule Id="Native"/></DependedModules><SubModules><SubModule><DLLName value="AlphaMod.dll"/>'
              '</SubModule></SubModules></Module>')
        write(os.path.join(g, "Modules", "BetaMod", "ModuleData", "lords.xml"), LORDS)
        write(os.path.join(g, "Modules", "BetaMod", "ModuleData", "items.xml"), ITEMS.replace("Sword A", "Sword Z"))
        write(os.path.join(g, "bin", "Win64_Shipping_Client", "TaleWorlds.Core.dll"), b"MZ SpawnTroop")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_cli(self, *argv, env_dir=True):
        global CHECKS
        argv = list(argv)
        if env_dir:
            argv = ["--game-dir", self.game] + argv
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = bl_query.main(argv)
            except SystemExit as ex:  # argparse usage errors
                code = ex.code
        return code, out.getvalue(), err.getvalue()

    def check(self, cond, msg=""):
        global CHECKS
        CHECKS += 1
        self.assertTrue(cond, msg)

    def eq(self, a, b, msg=""):
        global CHECKS
        CHECKS += 1
        self.assertEqual(a, b, msg)


class StringsTests(Base):
    def test_ascii_and_utf16_counts(self):
        code, out, _ = self.run_cli("strings", "AlphaMod", "Spellbook", "Zauber", "Nothing")
        self.eq(code, 0)
        self.check("FOUND   Spellbook  [AlphaMod.dll utf8=2 utf16=1]" in out, out)
        self.check("Zauber  [AlphaMod.dll utf8=0 utf16=1]" in out, out)
        self.check("MISSING Nothing" in out, out)

    def test_skips_library_dll_unless_all(self):
        code, out, _ = self.run_cli("strings", "alphamod", "Spellbook-in-library")
        self.eq(code, 1)
        code, out, _ = self.run_cli("strings", "alphamod", "Spellbook-in-library", "--all-dlls")
        self.eq(code, 0)
        self.check("0Harmony.dll" in out)

    def test_ignore_case(self):
        _, out, _ = self.run_cli("strings", "AlphaMod", "spellbook", "-i", "--json")
        data = json.loads(out)
        self.eq(data["terms"][0]["hits"][0]["utf8"], 3)
        self.eq(data["terms"][0]["hits"][0]["utf16"], 1)
        code, _, _ = self.run_cli("strings", "AlphaMod", "spellbook")
        self.eq(code, 1)

    def test_bin_needs_dll_and_file_path(self):
        code, _, err = self.run_cli("strings", "bin", "SpawnTroop")
        self.eq(code, 2)
        code, out, _ = self.run_cli("strings", "bin", "SpawnTroop", "--dll", "TaleWorlds.Core.dll")
        self.eq(code, 0)
        path = os.path.join(self.game, "Modules", "AlphaMod", "bin", "Win64_Shipping_Client", "AlphaMod.dll")
        code, out, _ = self.run_cli("strings", path, "Zauber", env_dir=False)
        self.eq(code, 0)


class XmlTests(Base):
    def test_attr_case_insensitive_name_and_bom(self):
        code, out, _ = self.run_cli("xml", "AlphaMod", "--file", "items.xml", "--tag", "Item",
                                    "--attr", "type=HandArmor", "--fields", "id")
        self.eq(code, 0)
        self.check("ModuleData/items.xml:3  Item  id=gloves_a" in out, out)
        self.check("gloves_b" in out and "sword_a" not in out, out)

    def test_id_and_full(self):
        code, out, _ = self.run_cli("xml", "AlphaMod", "--file", "items.xml", "--id", "gloves_a", "--full")
        self.eq(code, 0)
        self.check("<Armor arm_armor=\"3\"" in out, out)

    def test_contains_grep_and_limit(self):
        code, out, _ = self.run_cli("xml", "AlphaMod", "--file", "items.xml", "--tag", "Item", "--attr",
                                    "id=gloves", "--contains", "--limit", "1")
        self.eq(code, 0)
        self.check("... 1 more" in out, out)
        code, out, _ = self.run_cli("xml", "AlphaMod", "--file", "items.xml", "--tag", "Item", "--grep", "arm_armor")
        self.check("gloves_a" in out and "gloves_b" not in out, out)

    def test_malformed_is_skipped_with_fallback(self):
        code, out, err = self.run_cli("xml", "AlphaMod", "--tag", "Item", "--id", "broken_item")
        self.eq(code, 0)
        self.check("regex-fallback" in out and "bad.xml" in out and "skipped" in out, out)
        code, out, _ = self.run_cli("xml", "AlphaMod", "--tag", "Item", "--id", "broken_item", "--json")
        data = json.loads(out)
        self.eq(len(data["skipped"]), 1)
        self.check(data["skipped"][0]["reason"] != "")

    def test_all_modules_utf8_and_no_match(self):
        code, out, _ = self.run_cli("xml", "*", "--tag", "NPCCharacter", "--fields", "id,name")
        self.eq(code, 0)
        self.check("BetaMod/ModuleData/lords.xml:3  NPCCharacter  id=lord_1  name=Ünï" in out, out)
        code, out, _ = self.run_cli("xml", "BetaMod", "--tag", "Nope")
        self.eq(code, 1)

    def test_json_valid(self):
        code, out, _ = self.run_cli("xml", "BetaMod", "--tag", "Item", "--json", "--limit", "2")
        data = json.loads(out)
        self.eq((data["total"], data["shown"], len(data["matches"])), (3, 2, 2))


class OtherTests(Base):
    def test_files_modules_compare(self):
        code, out, _ = self.run_cli("files", "AlphaMod", "--glob", "*.dll")
        self.check("bin/Win64_Shipping_Client/AlphaMod.dll" in out, out)
        code, out, _ = self.run_cli("modules", "alpha")
        self.check("AlphaMod" in out and "v1.2.3" in out and "depends=Native" in out, out)
        code, out, _ = self.run_cli("compare", "AlphaMod", "BetaMod", "--file", "ModuleData/*.xml")
        self.eq(code, 0)
        self.check("different  moduledata/items.xml" in out and "only_in_b  moduledata/lords.xml" in out, out)
        code, out, _ = self.run_cli("compare", "BetaMod", "BetaMod")
        self.eq(code, 1)

    def test_resolution_and_exit_codes(self):
        code, out, err = self.run_cli("xml", "alphamod", "--tag", "Item", "--limit", "1")
        self.eq(code, 0)
        code, out, err = self.run_cli("xml", "AlfaMod", "--tag", "Item")
        self.eq(code, 2)
        self.check("AlphaMod" in err, err)
        code, out, err = self.run_cli("modules", "--game-dir", os.path.join(self.tmp, "nowhere"), env_dir=False)
        self.eq(code, 2)
        self.check("BANNERLORD_DIR" in err, err)
        code, _, _ = self.run_cli("xml")
        self.eq(code, 2)
        code, _, _ = self.run_cli("modules", "zzz")
        self.eq(code, 1)

    def test_read_only(self):
        def snapshot():
            return sorted((d, f, os.path.getsize(os.path.join(d, f)), os.path.getmtime(os.path.join(d, f)))
                          for d, _, fs in os.walk(self.game) for f in fs)
        before = snapshot()
        self.run_cli("xml", "*", "--tag", "Item")
        self.run_cli("strings", "AlphaMod", "Spellbook")
        self.run_cli("compare", "AlphaMod", "BetaMod")
        self.eq(before, snapshot())


if __name__ == "__main__":
    res = unittest.main(exit=False, verbosity=1).result
    print("assertions checked: %d, tests: %d, failures: %d, errors: %d" %
          (CHECKS, res.testsRun, len(res.failures), len(res.errors)))
    sys.exit(0 if res.wasSuccessful() else 1)
