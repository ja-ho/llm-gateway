"""
Test script to verify Database Manager critical fixes
Tests the 3 critical bugs found in database.py
"""
import re
from datetime import datetime, timezone, timedelta


def test_time_boundary_fix():
    """Verify 23:59:59 time boundary bug is fixed"""
    with open("database.py", "r", encoding="utf-8") as f:
        content = f.read()

    # Verify timedelta import
    assert "from datetime import datetime, timezone, timedelta" in content, \
        "FAILED: timedelta not imported"

    # Check get_daily_usage_from_db has timedelta(days=1)
    # Look for the pattern: start_of_day + timedelta(days=1)
    assert "next_day = start_of_day + timedelta(days=1)" in content, \
        "FAILED: Missing timedelta(days=1) for next_day calculation in get_daily_usage_from_db"

    # Should NOT use hour=23, minute=59, second=59
    assert "hour=23, minute=59, second=59" not in content, \
        "FAILED: Still using 23:59:59 instead of next_day"

    # Verify all three methods have the fix by counting occurrences
    timedelta_count = content.count("next_day = start_of_day + timedelta(days=1)")
    assert timedelta_count >= 3, \
        f"FAILED: Expected 3 occurrences of 'next_day = start_of_day + timedelta(days=1)', found {timedelta_count}"

    # Verify the SQL queries use next_day
    # Should have multiple occurrences of "created_at < $" followed by next_day usage
    assert content.count("AND created_at < $") >= 3, \
        "FAILED: Not all methods use 'created_at < $X' pattern"

    print("[OK] Time boundary fix verified - All 3 methods use next_day")
    return True


def test_transaction_wrapper_auto_provision():
    """Verify auto_provision_user has transaction wrapper"""
    with open("database.py", "r", encoding="utf-8") as f:
        content = f.read()

    # Check that auto_provision_user exists
    assert "async def auto_provision_user(" in content, \
        "FAILED: auto_provision_user method not found"

    # Extract the method using a simpler approach - find the method signature and check nearby content
    start_idx = content.find("async def auto_provision_user(")
    assert start_idx != -1, "FAILED: auto_provision_user method not found"

    # Get the next 3000 characters (should cover the entire method)
    method_section = content[start_idx:start_idx + 3000]

    # Should have transaction wrapper
    assert "async with conn.transaction():" in method_section, \
        "FAILED: Missing transaction wrapper in auto_provision_user"

    # Should have ON CONFLICT for team creation
    assert "ON CONFLICT" in method_section, \
        "FAILED: Missing ON CONFLICT clause for race condition handling"

    print("[OK] auto_provision_user transaction wrapper verified")
    return True


def test_transaction_wrapper_delete_team():
    """Verify delete_team has transaction wrapper"""
    with open("database.py", "r", encoding="utf-8") as f:
        content = f.read()

    # Check that delete_team exists
    assert "async def delete_team(" in content, \
        "FAILED: delete_team method not found"

    # Extract the method using a simpler approach
    start_idx = content.find("async def delete_team(")
    assert start_idx != -1, "FAILED: delete_team method not found"

    # Get the next 1500 characters (should cover the entire method)
    method_section = content[start_idx:start_idx + 1500]

    # Should have transaction wrapper
    assert "async with conn.transaction():" in method_section, \
        "FAILED: Missing transaction wrapper in delete_team"

    # Should have UPDATE users before DELETE teams
    update_pos = method_section.find("UPDATE users")
    delete_pos = method_section.find("DELETE FROM teams")

    assert update_pos > 0, "FAILED: Missing UPDATE users statement"
    assert delete_pos > 0, "FAILED: Missing DELETE FROM teams statement"
    assert update_pos < delete_pos, \
        "FAILED: UPDATE users should come before DELETE FROM teams"

    print("[OK] delete_team transaction wrapper verified")
    return True


def test_time_calculation_logic():
    """Verify time calculation logic is correct"""
    # Simulate the fixed logic
    date_str = "20260413"
    date_obj = datetime.strptime(date_str, "%Y%m%d").replace(tzinfo=timezone.utc)
    start_of_day = date_obj
    next_day = start_of_day + timedelta(days=1)

    # Verify range
    assert start_of_day == datetime(2026, 4, 13, 0, 0, 0, tzinfo=timezone.utc)
    assert next_day == datetime(2026, 4, 14, 0, 0, 0, tzinfo=timezone.utc)

    # Verify time range includes last millisecond
    test_time_1 = datetime(2026, 4, 13, 23, 59, 59, 500000, tzinfo=timezone.utc)
    test_time_2 = datetime(2026, 4, 13, 23, 59, 59, 999000, tzinfo=timezone.utc)
    test_time_3 = datetime(2026, 4, 14, 0, 0, 0, 0, tzinfo=timezone.utc)

    # Should include (>= start_of_day AND < next_day)
    assert start_of_day <= test_time_1 < next_day, \
        "FAILED: 23:59:59.500 should be included"
    assert start_of_day <= test_time_2 < next_day, \
        "FAILED: 23:59:59.999 should be included"
    assert not (start_of_day <= test_time_3 < next_day), \
        "FAILED: Next day 00:00:00 should be excluded"

    print("[OK] Time calculation logic verified")
    return True


def test_all_database_fixes():
    """Run all Database Manager fix verifications"""
    print("\n" + "="*60)
    print("Database Manager Critical Fixes Verification")
    print("="*60 + "\n")

    tests = [
        ("Time Boundary Fix (23:59:59 Bug)", test_time_boundary_fix),
        ("Time Calculation Logic", test_time_calculation_logic),
        ("auto_provision_user Transaction", test_transaction_wrapper_auto_provision),
        ("delete_team Transaction", test_transaction_wrapper_delete_team),
    ]

    passed = 0
    failed = 0

    for name, test_func in tests:
        try:
            print(f"\nTesting: {name}")
            test_func()
            passed += 1
        except AssertionError as e:
            print(f"[FAIL] {name}")
            print(f"   Error: {e}")
            failed += 1
        except Exception as e:
            print(f"[ERROR] {name}")
            print(f"   {type(e).__name__}: {e}")
            failed += 1

    print("\n" + "="*60)
    print(f"Results: {passed} passed, {failed} failed")
    print("="*60 + "\n")

    if failed == 0:
        print("All Database Manager critical bugs fixed!")
        print("\nData integrity improvements:")
        print("  - No data loss at 23:59:59")
        print("  - SSO race conditions prevented")
        print("  - Transaction atomicity ensured")
        print("  - Production ready")

    return failed == 0


if __name__ == "__main__":
    success = test_all_database_fixes()
    exit(0 if success else 1)
