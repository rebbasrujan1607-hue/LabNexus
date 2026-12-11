from sqlalchemy import inspect, text

from app.database import create_database_engine, _add_computer_metadata_columns, _add_computer_monitoring_enabled_column, _add_computer_deleted_at_column


def test_additive_device_metadata_migration_preserves_existing_computer(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'legacy-computers.sqlite'}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE computers (id INTEGER PRIMARY KEY, pc_code VARCHAR(32) NOT NULL)")
            connection.exec_driver_sql("INSERT INTO computers (id, pc_code) VALUES (41, 'DEV-MAC-01')")
        _add_computer_metadata_columns(engine)
        _add_computer_monitoring_enabled_column(engine)
        _add_computer_deleted_at_column(engine)
        columns = {column["name"] for column in inspect(engine).get_columns("computers")}
        assert {"id", "pc_code", "display_name", "description", "monitoring_enabled", "deleted_at"} <= columns
        with engine.connect() as connection:
            row = connection.execute(text("SELECT id, pc_code, display_name, description, monitoring_enabled, deleted_at FROM computers WHERE id=41")).one()
        assert row == (41, "DEV-MAC-01", None, None, 1, None)
        _add_computer_metadata_columns(engine)
        _add_computer_monitoring_enabled_column(engine)
        _add_computer_deleted_at_column(engine)
    finally:
        engine.dispose()
