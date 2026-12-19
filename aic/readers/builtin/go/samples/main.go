package main

import (
	"fmt"
	"os"

	"example.com/calc/calc"
)

var verbose bool

func init() {
	verbose = os.Getenv("CALC_VERBOSE") != ""
}

func main() {
	total, err := calc.Sum(os.Args[1:])
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	report(total)
}

func report(total int) {
	if verbose {
		fmt.Println("total:", total)
		return
	}
	fmt.Println(total)
}
