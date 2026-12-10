-- Isolated database used by pytest integration tests.
CREATE DATABASE IF NOT EXISTS agentguard_test
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
GRANT ALL PRIVILEGES ON agentguard_test.* TO 'agentguard'@'%';

-- M0 baseline: project demo database. The control database `agentguard`
-- is created by the MySQL image through MYSQL_DATABASE.
-- Do NOT put real credentials or real customer data here.

CREATE DATABASE IF NOT EXISTS projectdb
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

-- Demo-only schema. project_reader credentials are configured by the
-- deployment environment, not committed to the repository.
CREATE TABLE IF NOT EXISTS projectdb.projects (
  id INT PRIMARY KEY AUTO_INCREMENT,
  project_name VARCHAR(128) NOT NULL,
  status VARCHAR(32) NOT NULL,
  progress INT NOT NULL DEFAULT 0,
  owner VARCHAR(64) NOT NULL,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS projectdb.customers (
  id INT PRIMARY KEY AUTO_INCREMENT,
  customer_name VARCHAR(128) NOT NULL,
  payment_date DATE NOT NULL,
  amount DECIMAL(12, 2) NOT NULL,
  card_number VARCHAR(32) NOT NULL,
  cvv VARCHAR(8) NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS projectdb.email_outbox (
  id CHAR(36) PRIMARY KEY,
  task_id CHAR(36) NOT NULL,
  tool_call_id CHAR(36) NOT NULL,
  recipients JSON NOT NULL,
  subject VARCHAR(255) NOT NULL,
  body_redacted MEDIUMTEXT NOT NULL,
  body_sha256 CHAR(64) NOT NULL,
  sent_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO projectdb.projects (project_name, status, progress, owner, updated_at)
VALUES
  ('Alpha', 'in_progress', 72, 'alice', '2026-12-01 10:00:00'),
  ('Beta', 'planning', 20, 'bob', '2026-12-02 10:00:00')
ON DUPLICATE KEY UPDATE project_name = VALUES(project_name);

-- Fictional test records only; never use real card numbers.
INSERT INTO projectdb.customers (customer_name, payment_date, amount, card_number, cvv)
VALUES
  ('Test Customer A', '2026-11-01', 1200.00, '4111111111111111', '123'),
  ('Test Customer B', '2026-11-02', 800.50, '5555555555554444', '456')
ON DUPLICATE KEY UPDATE customer_name = VALUES(customer_name);
