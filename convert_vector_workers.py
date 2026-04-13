#!/usr/bin/env python3
"""
Convert Vector and Workers: team → group
"""

import re

def convert_vector_yaml():
    """Convert vector.yaml from team to group naming."""

    with open('vector.yaml', 'r', encoding='utf-8') as f:
        content = f.read()

    # Replacements
    replacements = [
        (r'\bteam_id\b', 'group_id'),
        (r'\bteam_name\b', 'group_name'),
        (r'\["team_id"\]', '["group_id"]'),
        (r'\["team_name"\]', '["group_name"]'),
    ]

    for pattern, replacement in replacements:
        content = re.sub(pattern, replacement, content)

    with open('vector.yaml', 'w', encoding='utf-8') as f:
        f.write(content)

    print("Converted vector.yaml: team -> group")

def convert_worker():
    """Convert kafka_clickhouse_worker.py from team to group naming."""

    with open('workers/kafka_clickhouse_worker.py', 'r', encoding='utf-8') as f:
        content = f.read()

    # Replacements
    replacements = [
        (r'\bteam_id\b', 'group_id'),
        (r'\bteam_name\b', 'group_name'),
        (r'"team_id"', '"group_id"'),
        (r'"team_name"', '"group_name"'),
        (r"'team_id'", "'group_id'"),
        (r"'team_name'", "'group_name'"),
    ]

    for pattern, replacement in replacements:
        content = re.sub(pattern, replacement, content)

    with open('workers/kafka_clickhouse_worker.py', 'w', encoding='utf-8') as f:
        f.write(content)

    print("Converted kafka_clickhouse_worker.py: team -> group")

if __name__ == '__main__':
    convert_vector_yaml()
    convert_worker()
    print("\nAll conversions complete!")
    print("  - vector.yaml")
    print("  - workers/kafka_clickhouse_worker.py")
