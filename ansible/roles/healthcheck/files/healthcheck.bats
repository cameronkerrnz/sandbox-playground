#!/usr/bin/env bats

@test "Gunicorn is running" {
  run systemctl is-active sandbox-gunicorn
  [ "$status" -eq 0 ]
  [ "$output" = "active" ]
}

@test "Celery is running" {
  run systemctl is-active sandbox-celery
  [ "$status" -eq 0 ]
  [ "$output" = "active" ]
}

@test "Redis is running" {
  run systemctl is-active redis-server
  [ "$status" -eq 0 ]
  [ "$output" = "active" ]
}

@test "PostgreSQL is running" {
  run systemctl is-active postgresql@16-main
  [ "$status" -eq 0 ]
  [ "$output" = "active" ]
}

@test "Apache is running" {
  run systemctl is-active apache2
  [ "$status" -eq 0 ]
  [ "$output" = "active" ]
}

@test "App directory exists" {
  [ -d /var/www/sandbox_app ]
}

@test "App virtualenv exists" {
  [ -d /var/www/sandbox_app.venv ]
  [ -x /var/www/sandbox_app.venv/bin/python3 ]
}

@test "Can connect to PostgreSQL" {
  run psql -U sandbox -d sandbox_app -c '\l'
  [ "$status" -eq 0 ]
}

@test "Can connect to Redis" {
  run redis-cli ping
  [ "$status" -eq 0 ]
  [ "$output" = "PONG" ]
}
