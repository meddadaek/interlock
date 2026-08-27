"""Prove the schema enforces what its comments claim.

Runs 001_schema.sql against a real (embedded) PostgreSQL and asserts that
each safety property actually holds at the database level -- not merely
in application code that a future contributor could forget to call.

    python db/test_schema.py
"""
import os
import shutil
import tempfile
from pathlib import Path

import pgserver
import psycopg

SCHEMA = Path(__file__).parent / "001_schema.sql"

ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"


def fresh_server():
    d = os.path.join(tempfile.gettempdir(), "ilk_pg_test")
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    srv = pgserver.get_server(d)
    srv.psql(SCHEMA.read_text(encoding="utf-8"))
    return psycopg.connect(srv.get_uri(), autocommit=True)


def run(conn, sql):
    """Returns (ok, rows | error-text). Autocommit means each call is its own
    transaction, so a rejection does not poison the checks that follow."""
    try:
        with conn.cursor() as cur:
            cur.execute(sql)
            return True, (cur.fetchall() if cur.description else [])
    except Exception as e:
        return False, str(e)


def rejects(conn, sql, label):
    ok, _ = run(conn, sql)
    if not ok:
        print(f"  PASS  rejected: {label}")
        return True
    print(f"  FAIL  ACCEPTED (should not have): {label}")
    return False


def accepts(conn, sql, label):
    ok, detail = run(conn, sql)
    if ok:
        print(f"  PASS  accepted: {label}")
        return True
    print(f"  FAIL  rejected (should have accepted): {label}\n        {str(detail)[:180]}")
    return False


def main():
    srv = fresh_server()
    ok = []

    print("\nseed")
    ok.append(accepts(srv, f"""
        INSERT INTO organizations (id, slug, name) VALUES
          ('{ORG_A}','clinic-a','Clinic A'),
          ('{ORG_B}','clinic-b','Clinic B');
    """, "two organisations"))

    print("\npassword storage")
    ok.append(rejects(srv, f"""
        INSERT INTO clinicians (org_id, email, password_hash, display_name)
        VALUES ('{ORG_A}','a@x.com','hunter2','A');
    """, "plaintext password"))

    ok.append(rejects(srv, f"""
        INSERT INTO clinicians (org_id, email, password_hash, display_name)
        VALUES ('{ORG_A}','b@x.com','$2b$12$abcdefghijklmnopqrstuv','B');
    """, "bcrypt hash (argon2id required)"))

    ok.append(accepts(srv, f"""
        INSERT INTO clinicians (id, org_id, email, password_hash, display_name, role)
        VALUES ('aaaaaaaa-0000-0000-0000-000000000001','{ORG_A}','doc@clinic-a.com',
                '$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$hash','Dr A','owner');
    """, "argon2id hash"))

    print("\ncase-insensitive email uniqueness (no citext)")
    ok.append(rejects(srv, f"""
        INSERT INTO clinicians (org_id, email, password_hash, display_name)
        VALUES ('{ORG_A}','DOC@Clinic-A.com',
                '$argon2id$v=19$m=65536,t=3,p=4$c29tZXNhbHQ$hash','Dupe');
    """, "same email in different case"))

    print("\nno PHI as patient reference")
    run(srv, f"""
        INSERT INTO agents (id, org_id, name, key_prefix, key_hash)
        VALUES ('bbbbbbbb-0000-0000-0000-000000000001','{ORG_A}','Rx Assist','ilk_a1b2',
                sha256('secret'::bytea));
    """)
    ok.append(rejects(srv, f"""
        INSERT INTO proposals (org_id, agent_id, patient_ref_hash, action, verdict)
        VALUES ('{ORG_A}','bbbbbbbb-0000-0000-0000-000000000001',
                'MRN-4471-Fatima-Benali', '{{}}'::jsonb, 'review');
    """, "raw MRN / patient name as patient_ref"))

    ok.append(accepts(srv, f"""
        INSERT INTO proposals (id, org_id, agent_id, patient_ref_hash, action, verdict)
        VALUES ('cccccccc-0000-0000-0000-000000000001','{ORG_A}',
                'bbbbbbbb-0000-0000-0000-000000000001',
                encode(sha256('mrn-4471'::bytea),'hex'),
                '{{"type":"prescribe"}}'::jsonb, 'review');
    """, "64-char hex hash"))

    print("\nevidence is mandatory and non-empty")
    run(srv, """
        INSERT INTO findings (id, proposal_id, type, severity, summary)
        VALUES ('dddddddd-0000-0000-0000-000000000001',
                'cccccccc-0000-0000-0000-000000000001','interaction','major','test');
    """)
    ok.append(rejects(srv, """
        INSERT INTO evidence (finding_id, source, quote)
        VALUES ('dddddddd-0000-0000-0000-000000000001','FDA label','   ');
    """, "blank evidence quote"))

    run(srv, """
        INSERT INTO evidence (id, finding_id, source, quote)
        VALUES ('eeeeeeee-0000-0000-0000-000000000001',
                'dddddddd-0000-0000-0000-000000000001','FDA label','Real label text.');
    """)
    ok.append(rejects(srv, """
        DELETE FROM evidence WHERE id='eeeeeeee-0000-0000-0000-000000000001';
    """, "deleting a finding's only evidence"))

    print("\ndecision requires a stated reason")
    ok.append(rejects(srv, """
        INSERT INTO decisions (proposal_id, clinician_id, decision, reason)
        VALUES ('cccccccc-0000-0000-0000-000000000001',
                'aaaaaaaa-0000-0000-0000-000000000001','approve','');
    """, "empty decision reason"))

    print("\naudit log is append-only")
    run(srv, f"""
        INSERT INTO audit_events (org_id, actor, action, hash)
        VALUES ('{ORG_A}','system','seed', sha256('x'::bytea));
    """)
    ok.append(rejects(srv, "UPDATE audit_events SET actor='tampered';",
                      "UPDATE on audit_events"))
    ok.append(rejects(srv, "DELETE FROM audit_events;", "DELETE on audit_events"))

    print("\nrow-level security isolates organisations")
    run(srv, """
        CREATE ROLE app NOLOGIN;
        GRANT USAGE ON SCHEMA public TO app;
        GRANT SELECT ON ALL TABLES IN SCHEMA public TO app;
    """)

    def count_as(org):
        run(srv, "SET ROLE app;")
        run(srv, f"SET interlock.org_id = '{org}';")
        ok, rows = run(srv, "SELECT count(*) FROM proposals;")
        run(srv, "RESET ROLE;")
        return rows[0][0] if ok and rows else -1

    own, other = count_as(ORG_A), count_as(ORG_B)
    isolated = own == 1 and other == 0
    print(f"  {'PASS' if isolated else 'FAIL'}  clinic-a sees {own} (expect 1), "
          f"clinic-b sees {other} (expect 0)")
    ok.append(isolated)

    passed, total = sum(bool(x) for x in ok), len(ok)
    print(f"\n{passed}/{total} checks passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
