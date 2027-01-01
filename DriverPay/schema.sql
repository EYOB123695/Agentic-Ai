-- DriverPay tables. Runs automatically the first time the Postgres volume is created.

CREATE TABLE IF NOT EXISTS drivers (
    driver_id      VARCHAR(20) PRIMARY KEY,
    full_name      VARCHAR(100) NOT NULL,
    phone          VARCHAR(20),
    pay_rate_type  VARCHAR(20) DEFAULT 'PER_LOAD',
    created_at     TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

-- load_number is the primary key, so the same load cannot be stored (or paid) twice.
CREATE TABLE IF NOT EXISTS loads (
    load_number        VARCHAR(50) PRIMARY KEY,
    driver_id          VARCHAR(20) REFERENCES drivers(driver_id),
    pickup_location    VARCHAR(200),
    delivery_location  VARCHAR(200),
    trip_date          DATE,
    gross_pay          NUMERIC(10,2) NOT NULL DEFAULT 0,
    fuel_surcharge     NUMERIC(10,2) DEFAULT 0,
    advances           NUMERIC(10,2) DEFAULT 0,
    deductions         NUMERIC(10,2) DEFAULT 0,
    net_pay            NUMERIC(10,2) NOT NULL DEFAULT 0,
    status             VARCHAR(20) DEFAULT 'PENDING',
    payroll_period     VARCHAR(20) NOT NULL,
    xml_source         VARCHAR(255),
    created_at         TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

-- One settlement per driver per payroll period.
CREATE TABLE IF NOT EXISTS settlements (
    settlement_id     SERIAL PRIMARY KEY,
    driver_id         VARCHAR(20) REFERENCES drivers(driver_id),
    payroll_period    VARCHAR(20) NOT NULL,
    total_gross       NUMERIC(10,2) DEFAULT 0,
    total_deductions  NUMERIC(10,2) DEFAULT 0,
    previous_balance  NUMERIC(10,2) DEFAULT 0,
    final_payable     NUMERIC(10,2) DEFAULT 0,
    status            VARCHAR(20) DEFAULT 'PENDING',
    approved_at       TIMESTAMPTZ,
    created_at        TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (driver_id, payroll_period)
);

CREATE TABLE IF NOT EXISTS audit_log (
    log_id       SERIAL PRIMARY KEY,
    action_type  VARCHAR(50) NOT NULL,
    load_number  VARCHAR(50),
    driver_id    VARCHAR(20),
    details      TEXT,
    created_at   TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);
