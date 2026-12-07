import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ledger_summary as ls  # noqa: E402

SAMPLE = ROOT / "samples" / "ledger_sample.csv"
HEADER = "날짜,구분,항목,금액\n"


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ls.main(argv)
    return code, out.getvalue(), err.getvalue()


class LedgerTestCase(unittest.TestCase):
    def write_csv(self, body, encoding="utf-8"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "ledger.csv"
        path.write_text(body, encoding=encoding)
        return path


class SampleTotals(LedgerTestCase):
    """samples/ledger_sample.csv의 기대값은 손으로 계산한 값이다."""

    def test_january_totals(self):
        code, out, _ = run_main([str(SAMPLE), "--month", "2026-01"])
        self.assertEqual(code, 0)
        self.assertIn("| 수입 | 주일헌금 | 4 | 5,025,000 |", out)
        self.assertIn("| 수입 | 십일조 | 2 | 6,300,000 |", out)
        self.assertIn("| 지출 | 전기료 | 1 | 412,300 |", out)
        self.assertIn("| 수입 | 6 | 11,325,000 |", out)
        self.assertIn("| 지출 | 3 | 887,800 |", out)
        self.assertIn("| 차액(수입-지출) | 9 | 10,437,200 |", out)

    def test_all_months_totals(self):
        code, out, _ = run_main([str(SAMPLE)])
        self.assertEqual(code, 0)
        self.assertIn("| 수입 | 7 | 12,325,000 |", out)
        self.assertIn("| 차액(수입-지출) | 10 | 11,437,200 |", out)

    def test_month_filter_with_no_entries(self):
        code, out, _ = run_main([str(SAMPLE), "--month", "2025-12"])
        self.assertEqual(code, 0)
        self.assertIn("해당 기간 내역 없음", out)
        self.assertIn("| 차액(수입-지출) | 0 | 0 |", out)


class Validation(LedgerTestCase):
    def assert_fails(self, body, expected_reason):
        path = self.write_csv(HEADER + body)
        code, out, err = run_main([str(path)])
        self.assertEqual(code, 2)
        self.assertEqual(out, "", "검증 실패 시 집계 결과를 출력하면 안 된다")
        self.assertIn(expected_reason, err)
        return err

    def test_rejects_negative_amount(self):
        self.assert_fails("2026-01-04,수입,주일헌금,-100\n", "금액")

    def test_rejects_decimal_amount(self):
        self.assert_fails("2026-01-04,수입,주일헌금,1000.5\n", "금액")

    def test_rejects_non_numeric_amount(self):
        self.assert_fails("2026-01-04,수입,주일헌금,천원\n", "금액")

    def test_rejects_unknown_kind(self):
        self.assert_fails("2026-01-04,기타,주일헌금,1000\n", "구분")

    def test_rejects_bad_date(self):
        self.assert_fails("2026-13-40,수입,주일헌금,1000\n", "날짜")

    def test_rejects_empty_item(self):
        self.assert_fails("2026-01-04,수입,,1000\n", "항목")

    def test_error_message_never_echoes_row_content(self):
        err = self.assert_fails("2026-01-04,수입,비밀항목XYZ,abc\n", "2행")
        self.assertNotIn("비밀항목XYZ", err)

    def test_reports_every_bad_line_number(self):
        body = "2026-01-04,수입,A,1000\n2026-01-05,수입,B,x\n2026-01-06,지출,C,y\n"
        err = self.assert_fails(body, "3행")
        self.assertIn("4행", err)
        self.assertIn("2개 행", err)

    def test_missing_column_fails(self):
        path = self.write_csv("날짜,구분,항목\n2026-01-04,수입,주일헌금\n")
        code, out, err = run_main([str(path)])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("금액", err)

    def test_missing_file_fails(self):
        code, _, err = run_main(["/nonexistent/ledger.csv"])
        self.assertEqual(code, 2)
        self.assertIn("찾을 수 없습니다", err)

    def test_bad_month_argument_is_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                ls.main([str(SAMPLE), "--month", "2026-1"])


class Behaviour(LedgerTestCase):
    def test_excel_bom_and_commas_are_accepted(self):
        path = self.write_csv(
            HEADER + '2026-01-04,수입,주일헌금,"1,000,000"\n', encoding="utf-8-sig"
        )
        code, out, _ = run_main([str(path)])
        self.assertEqual(code, 0)
        self.assertIn("| 수입 | 주일헌금 | 1 | 1,000,000 |", out)

    def test_duplicates_are_flagged_but_still_counted(self):
        path = self.write_csv(
            HEADER + "2026-01-04,수입,주일헌금,1000\n2026-01-04,수입,주일헌금,1000\n"
        )
        code, out, _ = run_main([str(path)])
        self.assertEqual(code, 0)
        self.assertIn("| 수입 | 주일헌금 | 2 | 2,000 |", out)
        self.assertIn("확인 필요", out)
        self.assertIn("행 번호 2, 3", out)

    def test_blank_rows_are_skipped(self):
        path = self.write_csv(HEADER + "2026-01-04,수입,주일헌금,1000\n,,,\n")
        code, out, _ = run_main([str(path)])
        self.assertEqual(code, 0)
        self.assertIn("빈 행 1건 제외", out)

    def test_no_duplicate_warning_for_distinct_rows(self):
        code, out, _ = run_main([str(SAMPLE)])
        self.assertEqual(code, 0)
        self.assertNotIn("점검 사항", out)


if __name__ == "__main__":
    unittest.main()
