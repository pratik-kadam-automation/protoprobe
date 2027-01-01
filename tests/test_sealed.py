import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import developer_tool
import sealed


class Sealed(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.pem, self.module = os.path.join(d.name, "dev.pem"), os.path.join(d.name, "developer_key.py")
        with open(self.module, "w") as f:
            f.write('PUBLIC_KEY = ""\n')
        developer_tool.new_key(self.pem, self.module, "a long password")
        with open(self.module) as f:
            self.public = f.read().split('"')[1]

    def record(self, text="Acme é", folder="one", name=""):
        path = os.path.join(self.dir, (name or folder) + ".txt")
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(sealed.seal(text, os.path.join(self.dir, folder), "1A2B", self.public))
        return path

    def test_only_the_developer_key_opens_it_and_it_names_the_copy(self):
        a, b, other = self.record(), self.record(name="again"), self.record(folder="two")
        with open(a, encoding="utf-8") as f, open(b, encoding="utf-8") as g:
            one, two = f.read(), g.read()
        self.assertNotIn("Acme", one)
        self.assertNotEqual(one, two)                                    # a new key every time
        text, who = developer_tool.open_record(a, self.pem, "a long password")
        self.assertEqual((text, who["machine"]), ("Acme é", "1A2B"))
        self.assertEqual(developer_tool.open_record(b, self.pem, "a long password")[1], who)
        self.assertNotEqual(developer_tool.open_record(other, self.pem, "a long password")[1]["fingerprint"], who["fingerprint"])
        with self.assertRaises(ValueError):
            developer_tool.open_record(a, self.pem, "wrong password")

    def test_changed_records_and_other_keys_are_refused(self):
        from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
        with open(self.record(), encoding="utf-8") as f:
            text = f.read()
        with self.assertRaisesRegex(ValueError, "another key"):
            sealed.unseal(text, X25519PrivateKey.generate())
        d = json.loads(text[len(sealed.HEAD):])
        d["machine"] = "9999"
        with self.assertRaisesRegex(ValueError, "was changed"):
            sealed.unseal(sealed.HEAD + json.dumps(d), X25519PrivateKey.generate())
        with self.assertRaisesRegex(ValueError, "not a locked"):
            sealed.unseal("hello", X25519PrivateKey.generate())

    def test_a_key_is_never_replaced_or_left_without_a_password(self):
        with self.assertRaises(SystemExit):
            developer_tool.new_key(self.pem, self.module, "a long password")
        with self.assertRaises(SystemExit):
            developer_tool.new_key(self.pem + "2", self.module, "short")
        with open(self.pem, "rb") as f:
            self.assertIn(b"ENCRYPTED", f.read())


if __name__ == "__main__":
    unittest.main()
