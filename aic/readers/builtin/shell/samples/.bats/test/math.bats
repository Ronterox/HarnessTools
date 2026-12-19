#!/usr/bin/env bats

load helper

setup() {
  export SCALE=2
}

@test "adds two numbers" {
  run add 1 2
  [ "$output" = "3" ]
}

@test 'scales by SCALE' {
  result=$(scale 3)
  [ "$result" = "6" ]
}
