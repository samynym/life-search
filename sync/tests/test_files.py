import io, sys, unittest, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import filetext, wa_files
from PIL import Image, ImageDraw, ImageFont

def picture(text):
    im = Image.new("RGB", (1400, 500), "white"); ImageDraw.Draw(im).text((40, 60), text, fill="black", font=ImageFont.load_default(48)); return im
def as_bytes(im, fmt): b = io.BytesIO(); im.save(b, fmt); return b.getvalue()
def lock(pdf, pw):
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter(); w.append_pages_from_reader(PdfReader(io.BytesIO(pdf))); w.encrypt(pw, algorithm="AES-256"); b = io.BytesIO(); w.write(b); return b.getvalue()

class Files(unittest.TestCase):
    def test_image(self):
        t, s = filetext.file_text(as_bytes(picture("Consultation 850.00"), "PNG")); self.assertEqual(s, "ok"); self.assertIn("850.00", t)
    def test_scan_and_lock(self):
        pdf = as_bytes(picture("Practice number 1234567"), "PDF")
        self.assertIn("1234567", filetext.file_text(pdf)[0])
        self.assertEqual(filetext.file_text(lock(pdf, "s3cret")), ("", "locked"))
        self.assertIn("1234567", filetext.file_text(lock(pdf, "s3cret"), passwords=("wrong", "s3cret"))[0])
    def test_docx(self):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z: z.writestr("word/document.xml", "<w:p><w:t>Hello &amp; bye</w:t></w:p>")
        self.assertEqual(filetext.file_text(b.getvalue(), "a.docx"), ("Hello & bye", "ok"))
    def test_bad_files(self):
        self.assertEqual(filetext.file_text(b"%PDF-1.4 rubbish")[1], "broken"); self.assertEqual(filetext.file_text(b"\0\1\2")[1], "unsupported")
    def test_mask(self):
        m = filetext.mask("8001015009087 and 4111-1111-1111-1111, call 0821234567, practice 0123456, R 1 250.00")
        self.assertEqual(m, "[ID number] and [card number], call 0821234567, practice 0123456, R 1 250.00")
    def test_rows(self):
        base = {"id": "waf-" + "a" * 24, "time": 1765000000, "chat": "C", "sender": "S", "words": ["a.pdf"], "path": "p"}
        r = wa_files.rows([{**base, "image": False}], {"p": {"text": "x" * 8000, "status": "ok"}})
        self.assertEqual(len(r), 3); self.assertEqual(len({x["id"] for x in r}), 3); self.assertTrue(all(len(x["id"]) < 64 for x in r))
        self.assertIn("not downloaded", wa_files.rows([{**base, "image": False}], {})[0]["text"])
        self.assertEqual(wa_files.rows([{**base, "image": True}], {"p": {"text": "", "status": "empty"}}), [])

if __name__ == "__main__": unittest.main()
