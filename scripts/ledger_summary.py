#!/usr/bin/env python3
"""재정 장부(CSV) 집계 스크립트.

계산은 스크립트가, 판단은 사람(과 모델)이 한다.

입력 CSV (헤더 필수): 날짜,구분,항목,금액
  - 날짜: YYYY-MM-DD
  - 구분: 수입 | 지출
  - 항목: 자유 텍스트 (예: 주일헌금, 전기료)
  - 금액: 0 이상의 정수(원). 천 단위 쉼표 허용.

개인정보 보호: 오류 메시지에는 행 번호와 사유만 출력하고 행 내용은 출력하지 않는다.
검증에 실패하면 집계 결과를 내지 않는다(종료 코드 2).

사용 예:
    python3 scripts/ledger_summary.py data/private/2026-01.csv
    python3 scripts/ledger_summary.py data/private/2026.csv --month 2026-01
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REQUIRED_COLUMNS = ("날짜", "구분", "항목", "금액")
KINDS = ("수입", "지출")
MAX_ERRORS_SHOWN = 20


@dataclass(frozen=True)
class Entry:
    line: int
    day: date
    kind: str
    item: str
    amount: int


def parse_amount(text: str) -> int:
    """'1,234,000' -> 1234000. 정수(0 이상)만 허용한다."""
    cleaned = text.strip().replace(",", "")
    if not (cleaned.isascii() and cleaned.isdigit()):
        raise ValueError("금액 형식 오류")
    return int(cleaned)


def parse_rows(rows):
    """(행 번호, dict) 목록을 검증해 (Entry 목록, 오류 목록, 빈 행 수)로 돌려준다."""
    entries: list[Entry] = []
    errors: list[tuple[int, str]] = []
    blank = 0
    for line, row in rows:
        values = {c: (row.get(c) or "").strip() for c in REQUIRED_COLUMNS}
        if not any(values.values()):
            blank += 1
            continue
        problems = []
        try:
            day = date.fromisoformat(values["날짜"])
        except ValueError:
            day = None
            problems.append("날짜 형식 오류(YYYY-MM-DD)")
        if values["구분"] not in KINDS:
            problems.append("구분은 '수입' 또는 '지출'이어야 함")
        if not values["항목"]:
            problems.append("항목 비어 있음")
        try:
            amount = parse_amount(values["금액"])
        except ValueError:
            amount = None
            problems.append("금액은 0 이상의 정수여야 함")
        if problems:
            errors.append((line, "; ".join(problems)))
        else:
            entries.append(Entry(line, day, values["구분"], values["항목"], amount))
    return entries, errors, blank


def read_ledger(path: Path):
    """CSV를 읽어 parse_rows 결과를 돌려준다. 헤더가 틀리면 ValueError."""
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError("빈 파일")
        reader.fieldnames = [name.strip() for name in reader.fieldnames]
        missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise ValueError("필수 열 누락: " + ", ".join(missing))
        rows = [(reader.line_num, row) for row in reader]
    return parse_rows(rows)


def find_duplicates(entries):
    """날짜·구분·항목·금액이 모두 같은 행 묶음을 찾는다(삭제하지 않고 알리기만 한다)."""
    groups = defaultdict(list)
    for e in entries:
        groups[(e.day, e.kind, e.item, e.amount)].append(e.line)
    return [lines for lines in groups.values() if len(lines) > 1]


def summarize(entries):
    """구분·항목별 [건수, 합계]와 구분별 [건수, 합계]를 돌려준다."""
    by_item = {k: defaultdict(lambda: [0, 0]) for k in KINDS}
    by_kind = {k: [0, 0] for k in KINDS}
    for e in entries:
        cell = by_item[e.kind][e.item]
        cell[0] += 1
        cell[1] += e.amount
        by_kind[e.kind][0] += 1
        by_kind[e.kind][1] += e.amount
    return by_item, by_kind


def format_report(entries, blank=0, month=None):
    by_item, by_kind = summarize(entries)
    out = []
    if entries:
        first = min(e.day for e in entries)
        last = max(e.day for e in entries)
        period = f"{first} ~ {last}"
    else:
        period = "해당 기간 내역 없음"
    title = f"## 재정 집계 ({period})"
    if month:
        title += f" — {month} 필터 적용"
    out += [title, "", "| 구분 | 항목 | 건수 | 합계(원) |", "|---|---|---:|---:|"]
    for kind in KINDS:
        for item, (count, total) in sorted(
            by_item[kind].items(), key=lambda kv: (-kv[1][1], kv[0])
        ):
            out.append(f"| {kind} | {item} | {count} | {total:,} |")
    income_n, income = by_kind["수입"]
    expense_n, expense = by_kind["지출"]
    out += [
        "",
        "| 합계 | 건수 | 금액(원) |",
        "|---|---:|---:|",
        f"| 수입 | {income_n} | {income:,} |",
        f"| 지출 | {expense_n} | {expense:,} |",
        f"| 차액(수입-지출) | {income_n + expense_n} | {income - expense:,} |",
        "",
        f"집계 대상 {len(entries)}건 (빈 행 {blank}건 제외)",
    ]
    duplicates = find_duplicates(entries)
    if duplicates:
        out += ["", "## 점검 사항"]
        for lines in duplicates:
            joined = ", ".join(str(n) for n in lines)
            out.append(
                f"- 확인 필요: 날짜·구분·항목·금액이 같은 행 {len(lines)}건 (행 번호 {joined}). "
                "집계에는 모두 포함됨."
            )
    return "\n".join(out)


def month_arg(value: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        raise argparse.ArgumentTypeError("YYYY-MM 형식이어야 합니다 (예: 2026-01)")
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="재정 장부(CSV) 집계")
    parser.add_argument("csv_path", type=Path, help="장부 CSV 경로")
    parser.add_argument("--month", type=month_arg, help="해당 월만 집계 (YYYY-MM)")
    args = parser.parse_args(argv)

    try:
        entries, errors, blank = read_ledger(args.csv_path)
    except FileNotFoundError:
        print("오류: 파일을 찾을 수 없습니다.", file=sys.stderr)
        return 2
    except (ValueError, UnicodeDecodeError) as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 2

    if errors:
        print(f"검증 실패: {len(errors)}개 행에 오류가 있어 집계하지 않습니다.", file=sys.stderr)
        for line, reason in errors[:MAX_ERRORS_SHOWN]:
            print(f"  - {line}행: {reason}", file=sys.stderr)
        if len(errors) > MAX_ERRORS_SHOWN:
            print(f"  ... 외 {len(errors) - MAX_ERRORS_SHOWN}건", file=sys.stderr)
        return 2

    if args.month:
        entries = [e for e in entries if f"{e.day:%Y-%m}" == args.month]
    print(format_report(entries, blank, args.month))
    return 0


if __name__ == "__main__":
    sys.exit(main())
