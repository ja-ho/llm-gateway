#!/usr/bin/env python3
"""
Convert database.py: team → group
Automated conversion script for hierarchical groups refactoring.
"""

import re

def convert_database_py():
    """Convert database.py from team to group naming."""

    with open('database.py', 'r', encoding='utf-8') as f:
        content = f.read()

    # Conversion mappings (order matters!)
    replacements = [
        # SQL table names
        (r'\bteams\b', 'groups'),

        # Column names
        (r'\bteam_id\b', 'group_id'),
        (r'\bteam_name\b', 'group_name'),

        # Function/method names
        (r'\bget_team_by_id\b', 'get_group_by_id'),
        (r'\bget_all_teams\b', 'get_all_groups'),
        (r'\bcreate_team\b', 'create_group'),
        (r'\bupdate_team\b', 'update_group'),
        (r'\bdelete_team\b', 'delete_group'),
        (r'\badd_user_to_team\b', 'add_user_to_group'),
        (r'\bremove_user_from_team\b', 'remove_user_from_group'),
        (r'\bget_team_members\b', 'get_group_members'),
        (r'\bget_daily_team_usage\b', 'get_daily_group_usage'),
        (r'\bcheck_team_model_access\b', 'check_group_model_access'),
        (r'\bcheck_team_route_access\b', 'check_group_route_access'),
        (r'\bget_or_create_team\b', 'get_or_create_group'),

        # Comments and docstrings - use word boundaries
        (r'\bTeam Management\b', 'Group Management'),
        (r'\bTeam-based\b', 'Group-based'),
        (r'\bteam\b', 'group'),
        (r'\bTeam\b', 'Group'),

        # Function parameters and variables (after other replacements)
        # These are already handled by the column name replacements above
    ]

    # Apply replacements
    for pattern, replacement in replacements:
        content = re.sub(pattern, replacement, content)

    # Write back
    with open('database.py', 'w', encoding='utf-8') as f:
        f.write(content)

    print("✅ Converted database.py: team → group")
    print("📊 Changes made:")
    print("   - teams → groups (table)")
    print("   - team_id → group_id")
    print("   - team_name → group_name")
    print("   - All Team* methods → Group*")

if __name__ == '__main__':
    convert_database_py()
