package calc

import (
	"errors"
	"strconv"
)

var ErrEmpty = errors.New("nothing to add")

func Sum(args []string) (int, error) {
	if len(args) == 0 {
		return 0, ErrEmpty
	}
	total := 0
	for _, a := range args {
		n, err := parse(a)
		if err != nil {
			return 0, err
		}
		total += n
	}
	return total, nil
}

func parse(s string) (int, error) {
	return strconv.Atoi(s)
}
