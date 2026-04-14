#!/usr/bin/env python3
"""
Convert ClickHouse schema: team → group
"""

import re

def convert_clickhouse_schema():
    """Convert clickhouse/schema.sql from team to group naming."""

    with open('clickhouse/schema.sql', 'r', encoding='utf-8') as f:
        content = f.read()

    # Conversion mappings (order matters!)
    replacements = [
        # Column names
        (r'\bteam_id\b', 'group_id'),
        (r'\bteam_name\b', 'group_name'),

        # Index names
        (r'\bidx_team_id\b', 'idx_group_id'),

        # View names
        (r'\bdaily_usage_by_team_mv\b', 'daily_usage_by_group_mv'),

        # Comments and descriptions
        (r'\bTeam context\b', 'Group context'),
        (r'\bUser/Team\b', 'User/Group'),
        (r'\bby team\b', 'by group'),
        (r'\(by team\)', '(by group)'),
    ]

    # Apply replacements
    for pattern, replacement in replacements:
        content = re.sub(pattern, replacement, content)

    # Write back
    with open('clickhouse/schema.sql', 'w', encoding='utf-8') as f:
        f.write(content)

    print("Converted ClickHouse schema: team -> group")
    print("Changes:")
    print("  - team_id -> group_id")
    print("  - team_name -> group_name")
    print("  - idx_team_id -> idx_group_id")
    print("  - daily_usage_by_team_mv -> daily_usage_by_group_mv")

if __name__ == '__main__':
    convert_clickhouse_schema()
