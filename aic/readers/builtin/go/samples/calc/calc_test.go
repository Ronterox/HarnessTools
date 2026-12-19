package calc

import "testing"

func TestSum(t *testing.T) {
	got, err := Sum([]string{"1", "2"})
	if err != nil || got != 3 {
		t.Fatalf("Sum = %d, %v", got, err)
	}
}
