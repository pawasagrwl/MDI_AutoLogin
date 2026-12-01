"""Accounts CSV parser (shared with data_probe.py)."""
from accounts_csv import read_accounts_csv


def _csv(tmp_path, text, encoding="utf-8"):
    p = tmp_path / "accounts.csv"
    p.write_bytes(text.encode(encoding))
    return p


def test_header_any_order(tmp_path):
    rows, skipped = read_accounts_csv(_csv(tmp_path, "password,name,username\npw1,Alice,u1\n"))
    assert rows == [("Alice", "u1", "pw1")] and skipped == []


def test_headerless_three_columns(tmp_path):
    rows, _ = read_accounts_csv(_csv(tmp_path, "Alice, u1, pw1\nBob,u2,pw2\n"))
    assert rows == [("Alice", "u1", "pw1"), ("Bob", "u2", "pw2")]


def test_two_columns_have_no_name(tmp_path):
    rows, _ = read_accounts_csv(_csv(tmp_path, "u1,pw1\n"))
    assert rows == [("", "u1", "pw1")]


def test_semicolon_delimiter(tmp_path):
    rows, _ = read_accounts_csv(_csv(tmp_path, "name;username;pswd\nA;u1;p;w\n"))
    assert rows == [("A", "u1", "p;w")]


def test_comments_and_blank_lines_skipped_silently(tmp_path):
    rows, skipped = read_accounts_csv(_csv(tmp_path, "# accounts\n\nA,u1,pw1\n   \n"))
    assert rows == [("A", "u1", "pw1")] and skipped == []


def test_unquoted_comma_glued_into_last_column_password(tmp_path):
    rows, _ = read_accounts_csv(_csv(tmp_path, "A,u1,pa,ss\n"))
    assert rows == [("A", "u1", "pa,ss")]


def test_empty_password_skipped_with_line_number(tmp_path):
    rows, skipped = read_accounts_csv(_csv(tmp_path, "name,username,password\nA,u1,\nB,u2,pw2\n"))
    assert rows == [("B", "u2", "pw2")]
    assert skipped == [(2, "username or password is empty")]


def test_duplicate_skipped(tmp_path):
    rows, skipped = read_accounts_csv(_csv(tmp_path, "A,u1,pw1\nB,U1,pw2\n"))
    assert rows == [("A", "u1", "pw1")] and skipped == [(2, "duplicate username")]


def test_not_enough_columns(tmp_path):
    rows, skipped = read_accounts_csv(_csv(tmp_path, "A,u1,pw1\nonlyone\n"))
    assert skipped == [(2, "not enough columns")]


def test_cp1252_file(tmp_path):
    rows, _ = read_accounts_csv(_csv(tmp_path, "André,u1,pw1\n", encoding="cp1252"))
    assert rows == [("André", "u1", "pw1")]


def test_utf8_bom_header(tmp_path):
    rows, _ = read_accounts_csv(_csv(tmp_path, "﻿name,username,password\nA,u1,pw1\n"))
    assert rows == [("A", "u1", "pw1")]


def test_skip_reasons_never_contain_cell_text(tmp_path):
    _, skipped = read_accounts_csv(_csv(tmp_path, "A,u1,pw1\nB,secretuser,\nC,u1,secretpw\nsecretlonely\n"))
    text = repr(skipped)
    assert "secret" not in text and len(skipped) == 3
