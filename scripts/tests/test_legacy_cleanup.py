import sqlite3

import pytest

from scripts.migrations.remove_legacy_incidents import run


def legacy_database(path, *, invalid=False):
    with sqlite3.connect(path) as db:
        db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE labs (id INTEGER PRIMARY KEY, lab_code TEXT, is_demo BOOLEAN);
            CREATE TABLE computers (id INTEGER PRIMARY KEY, lab_id INTEGER REFERENCES labs(id), is_demo BOOLEAN);
            CREATE TABLE diagnostics (id INTEGER PRIMARY KEY, computer_id INTEGER REFERENCES computers(id), is_demo BOOLEAN, data_source TEXT, details TEXT);
            CREATE TABLE demo_simulation_runs (id TEXT PRIMARY KEY);
            CREATE TABLE demo_simulation_observations (id INTEGER PRIMARY KEY, simulation_run_id TEXT REFERENCES demo_simulation_runs(id), diagnostic_id INTEGER REFERENCES diagnostics(id));
            CREATE TABLE faults (id INTEGER PRIMARY KEY, computer_id INTEGER REFERENCES computers(id), is_demo BOOLEAN,
              title TEXT NOT NULL, simulation_run_id TEXT REFERENCES demo_simulation_runs(id), simulation_request_key TEXT,
              CONSTRAINT once_per_request UNIQUE (simulation_request_key));
            CREATE INDEX ix_faults_computer ON faults(computer_id);
            CREATE INDEX ix_faults_simulation_run_id ON faults(simulation_run_id);
            CREATE TABLE repairs (id INTEGER PRIMARY KEY, fault_id INTEGER REFERENCES faults(id));
            CREATE TABLE incidents (id INTEGER PRIMARY KEY);
            CREATE TABLE incident_faults (id INTEGER PRIMARY KEY, incident_id INTEGER REFERENCES incidents(id), fault_id INTEGER REFERENCES faults(id));
            CREATE TRIGGER diagnostics_are_append_only_delete BEFORE DELETE ON diagnostics
              BEGIN SELECT RAISE(ABORT, 'append only'); END;
            INSERT INTO labs VALUES (1,'DEMO-DBMS-LAB',1),(2,'REAL',0);
            INSERT INTO computers VALUES (1,1,1),(2,2,0);
            INSERT INTO diagnostics VALUES (1,1,1,'sample','original'),(2,1,1,'sample','SIMULATED: test'),(3,2,0,'agent','original');
            INSERT INTO demo_simulation_runs VALUES ('run');
            INSERT INTO demo_simulation_observations VALUES (1,'run',2);
            INSERT INTO faults VALUES (1,2,0,'real',NULL,NULL),(2,1,1,'original',NULL,NULL),(3,1,1,'simulated','run','run:0');
            INSERT INTO repairs VALUES (1,1);
            INSERT INTO incidents VALUES (1);
            INSERT INTO incident_faults VALUES (1,1,1);
        """)
        if invalid:
            db.execute("DROP TRIGGER diagnostics_are_append_only_delete")
            db.execute("UPDATE diagnostics SET is_demo=0, data_source='agent' WHERE id=2")


def test_offline_cleanup_preserves_original_data_and_is_idempotent(tmp_path):
    path = tmp_path / "database.sqlite"
    legacy_database(path)
    result, backup = run(path, tmp_path / "backups")
    assert result == {"diagnostics": 1, "faults": 1, "tables": 4}
    assert backup.is_file() and backup.stat().st_mode & 0o077 == 0
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT id FROM diagnostics ORDER BY id").fetchall() == [(1,), (3,)]
        assert db.execute("SELECT id,title FROM faults ORDER BY id").fetchall() == [(1, "real"), (2, "original")]
        assert db.execute("SELECT * FROM repairs").fetchall() == [(1, 1)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM diagnostics WHERE id=1")
    assert run(path, tmp_path / "backups") == ({"diagnostics": 0, "faults": 0, "tables": 0}, None)


def test_ambiguous_provenance_rolls_back(tmp_path):
    path = tmp_path / "database.sqlite"
    legacy_database(path, invalid=True)
    with pytest.raises(RuntimeError, match="provenance is ambiguous"):
        run(path, tmp_path / "backups")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM incidents").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM diagnostics").fetchone() == (3,)
        assert db.execute("SELECT count(*) FROM faults").fetchone() == (3,)
