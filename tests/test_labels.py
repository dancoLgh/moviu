import unittest

from moviu_server.labels import LabelError, encode_label


TSPL = 'SIZE 60 mm,40 mm\nGAP 2 mm,0\nCLS\nTEXT 24,24,"3",0,1,1,"Moviu"\nPRINT 1'
EPL = 'N\nq480\nQ320,16\nA24,24,0,3,1,1,N,"Moviu"\nP1'
CPCL = "! 0 200 200 320 1\nTEXT 4 0 24 24 Moviu\nFORM\nPRINT"
SAMPLES = {"tspl": TSPL, "epl": EPL, "cpcl": CPCL}


class LabelEncodingTests(unittest.TestCase):
    def test_ready_labels_have_only_the_expected_command_bytes(self):
        for mode, job in SAMPLES.items():
            expected = job.replace("\n", "\r\n") + "\r\n"
            for newline in ("\r", "\n", "\r\n"):
                for final in ("", newline):
                    with self.subTest(mode=mode, newline=newline, final=final):
                        payload, text = encode_label(mode, job.replace("\n", newline) + final)
                        self.assertEqual(text, expected)
                        self.assertEqual(payload, expected.encode("ascii"))

    def test_mixed_terminators_keep_whitespace_and_literal_backslashes(self):
        field = r"  Café\n\x1b\ref  " + "\t "
        job = f"\r\n! 0 200 200 320 1\rTEXT 4 0 24 24 {field}\nFORM\r\nPRINT\n\n"
        expected = f"\r\n! 0 200 200 320 1\r\nTEXT 4 0 24 24 {field}\r\nFORM\r\nPRINT\r\n\r\n"
        payload, text = encode_label("cpcl", job)
        self.assertEqual(text, expected)
        self.assertEqual(payload, expected.encode("latin-1"))
        self.assertIn(b"Caf\xe9", payload)
        self.assertNotIn(b"\x1b", payload)

    def test_non_ascii_data_respects_the_selected_encoding_without_prefixes(self):
        for encoding, char, encoded in (
            ("latin-1", "ñ", b"\xf1"),
            ("ISO-8859-1", "ñ", b"\xf1"),
            ("CP850", "ñ", b"\xa4"),
            ("cp858", "€", b"\xd5"),
            ("cp1252", "€", b"\x80"),
            ("UTF-8", "茶", b"\xe8\x8c\xb6"),
        ):
            with self.subTest(encoding=encoding):
                payload, text = encode_label("epl", EPL.replace("Moviu", char), encoding)
                expected = b'N\r\nq480\r\nQ320,16\r\nA24,24,0,3,1,1,N,"' + encoded
                self.assertEqual(payload, expected + b'"\r\nP1\r\n')
                self.assertIn(char, text)

    def test_unsupported_codecs_and_unrepresentable_characters_do_not_print(self):
        for encoding in ("utf-16", "utf-7", "unicode_escape", "rot13", "base64", "", 42):
            with self.subTest(encoding=encoding):
                with self.assertRaisesRegex(LabelError, "[Cc]odificación"):
                    encode_label("tspl", TSPL, encoding)
        for encoding in (None, "ascii", "cp1252"):
            with self.subTest(encoding=encoding):
                with self.assertRaisesRegex(LabelError, "incompatibles"):
                    encode_label("cpcl", CPCL.replace("Moviu", "茶"), encoding)

    def test_tspl_case_is_preserved_and_all_print_commands_are_counted(self):
        label = TSPL.replace("CLS", "cls").replace("PRINT 1", "print 501")
        payload, _ = encode_label("tspl", label)
        self.assertEqual(payload, (label.replace("\n", "\r\n") + "\r\n").encode("ascii"))
        with self.assertRaisesRegex(LabelError, "1000"):
            encode_label("tspl", label + "\n" + label)

    def test_concatenated_labels_keep_both_jobs(self):
        for mode, job in SAMPLES.items():
            with self.subTest(mode=mode):
                payload, _ = encode_label(mode, job + "\n" + job)
                self.assertEqual(payload, encode_label(mode, job)[0] * 2)

    def test_binary_graphics_and_control_characters_require_raw(self):
        for mode, job in (
            ("tspl", 'CLS\nBITMAP 0,0,2,1,0,AB\nPRINT 1'),
            ("tspl", 'CLS\nDOWNLOAD "FILE",2,AB\nPRINT 1'),
            ("epl", "N\nGW0,0,2,1,AB\nP1"),
            ("cpcl", "! 0 200 200 320 1\nCG 2 1 0 0 AB\nPRINT"),
            ("cpcl", "! 0 200 200 320 1\nC-GRAPHICS 2 1 0 0 AB\nPRINT"),
            ("epl", b"N\nP1"),
            ("tspl", TSPL.replace("Moviu", "\x1b@")),
            ("epl", EPL.replace("Moviu", "\x00")),
            ("cpcl", CPCL.replace("Moviu", "\x1dV")),
        ):
            with self.subTest(mode=mode, job=job), self.assertRaisesRegex(LabelError, "raw"):
                encode_label(mode, job)


class LabelFramingTests(unittest.TestCase):
    def test_invalid_modes_and_content_types_raise_domain_errors(self):
        for mode in ("zpl", "raw", "other", None):
            with self.subTest(mode=mode), self.assertRaises(LabelError):
                encode_label(mode, EPL)
        for value in (None, 1, [], {}, "", " \t\r\n"):
            with self.subTest(value=value), self.assertRaises(LabelError):
                encode_label("epl", value)

    def test_rejects_incomplete_or_malformed_jobs_and_trailing_commands(self):
        for mode, jobs in (
            ("tspl", ("PRINT 1", "CLS", "CLS\nPRINT", "CLS\nPRINT 2,\nPRINT 1", TSPL + "\nCLS")),
            ("epl", ("P1", "N", "N\nPX", "N\nP1,0", "N\nP-1", EPL + "\nP1")),
            ("cpcl", (
                "PRINT", "! 0 200 200 320 1", "! 0 200 x 100 1\nPRINT", "! 0 200 200 0 1\nPRINT",
                CPCL + "\nFORM", "! 0 200 200 320 1\n" + CPCL,
            )),
        ):
            for job in jobs:
                with self.subTest(mode=mode, job=job), self.assertRaises(LabelError):
                    encode_label(mode, job)

    def test_wrong_language_does_not_silently_pass_through(self):
        for mode in SAMPLES:
            for language, job in SAMPLES.items():
                if language != mode:
                    with self.subTest(mode=mode, language=language), self.assertRaises(LabelError):
                        encode_label(mode, job)

    def test_copy_limit_includes_sets_and_concatenated_jobs(self):
        for mode, job in (
            ("tspl", TSPL.replace("PRINT 1", "PRINT 25, 20")),
            ("epl", EPL.replace("P1", "P25,20")),
            ("cpcl", CPCL.replace("320 1", "320 500")),
        ):
            with self.subTest(mode=mode):
                encode_label(mode, job + "\n" + job)
                with self.assertRaisesRegex(LabelError, "1000"):
                    encode_label(mode, "\n".join([job] * 3))
        for mode, job in (
            ("tspl", "CLS\nPRINT 0,1"),
            ("epl", "N\nP0"),
            ("cpcl", "! 0 200 200 320 0\nPRINT"),
        ):
            with self.subTest(mode=mode), self.assertRaisesRegex(LabelError, "cero"):
                encode_label(mode, job)

    def test_byte_limit_accounts_for_crlf_and_multibyte_encoding(self):
        available = 1024 * 1024 - len(encode_label("epl", EPL)[0])
        job = EPL.replace("Moviu", "Moviu" + "x" * available)
        self.assertEqual(len(encode_label("epl", job)[0]), 1024 * 1024)
        for too_big in (job + "\n\n", job.replace("Moviu", "Moviú"), "x" * (1024 * 1024 + 1)):
            with self.assertRaisesRegex(LabelError, "1 MiB"):
                encode_label("epl", too_big, "utf-8")

    def test_line_limit_counts_blank_lines(self):
        encode_label("epl", "\n" * 9998 + "N\nP1")
        with self.assertRaisesRegex(LabelError, "10000"):
            encode_label("epl", "\n" * 9999 + "N\nP1")


if __name__ == "__main__":
    unittest.main()
