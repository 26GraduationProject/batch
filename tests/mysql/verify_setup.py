"""Check the SQL change record without executing it or connecting to a database.

Run: python3 tests/mysql/verify_setup.py
This replaces the old disposable-MySQL migration test: 004 is a change record,
not an automated migration. It does not validate MySQL syntax or runtime behavior.
"""
from pathlib import Path
import re


def main():
    root = Path(__file__).resolve().parents[2]
    source = (root / 'sql/004_setup_recommendation_ai_writer.sql').read_text()
    sql = re.sub(r'--[^\n]*', '', source)
    statements = [part.strip() for part in re.split(r';(?=\s*(?:\n|$))', sql) if part.strip()]
    creates = re.findall(r'CREATE TABLE `([^`]+)`', sql)
    alters = re.findall(r'ALTER TABLE `([^`]+)`', sql)
    grants = re.findall(r"ON `inpose`\.`([^`]+)` TO 'aiWriter'@'%';", sql)

    # Limit this record to the intended schema/account and non-data operations.
    assert creates == ['recommendAiGeneration', 'recommendAiHead'], creates
    assert alters == ['userFeedAiModel', 'feedCluster', 'userFeedCluster'], alters
    assert set(grants) == {
        'feedAiModel', 'feedCluster', 'userFeedAiModel', 'userFeedCluster',
        'recommendAiGeneration', 'recommendAiHead',
    }, grants
    assert len(grants) == 6 and len(statements) == 12
    assert all(re.match(r'^(USE `inpose`$|CREATE TABLE |ALTER TABLE |GRANT )', stmt)
               for stmt in statements)
    assert not re.search(r'\b(?:FOREIGN KEY|REFERENCES|DROP|TRUNCATE|CREATE USER|GRANT OPTION)\b', sql)

    # Catch accidental coupling of independent mapping, data, and policy versions.
    generation = next(stmt for stmt in statements if stmt.startswith('CREATE TABLE `recommendAiGeneration`'))
    head = next(stmt for stmt in statements if stmt.startswith('CREATE TABLE `recommendAiHead`'))
    mapping = next(stmt for stmt in statements if stmt.startswith('ALTER TABLE `feedCluster`'))
    assert '`surface`' not in generation and '`servingPolicyVersion`' not in generation
    assert '`storedM`' in generation and '`preferenceFormatVersion`' in generation
    assert '`servingPolicyVersion`' in head
    assert '`generationId`' not in mapping and '`ownerUserId`' not in mapping
    assert '(`feedAiModelId`, `feedId`)' in mapping
    assert 'userProfileCluster' not in sql and 'userRecommendList' not in sql
    print('Static SQL record check passed: 2 CREATE, 3 ALTER, 6 GRANT; no database execution.')


if __name__ == '__main__':
    main()
