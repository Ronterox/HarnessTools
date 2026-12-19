package cmd

import (
	"fmt"
	"os"

	"github.com/spf13/cobra"
)

var rootCmd = &cobra.Command{
	Use:   "todo",
	Short: "A tiny todo list",
}

var addCmd = &cobra.Command{
	Use:  "add",
	Args: cobra.MinimumNArgs(1),
	Run: func(c *cobra.Command, args []string) {
		save(args[0])
	},
}

var listCmd = &cobra.Command{
	Use:  "list",
	RunE: listItems,
}

func init() {
	rootCmd.AddCommand(addCmd, listCmd)
}

func Execute() {
	if err := rootCmd.Execute(); err != nil {
		os.Exit(1)
	}
}

func listItems(c *cobra.Command, args []string) error {
	data, err := os.ReadFile("todo.txt")
	if err != nil {
		return err
	}
	fmt.Print(string(data))
	return nil
}

func save(item string) {
	f, err := os.OpenFile("todo.txt", os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o644)
	if err != nil {
		return
	}
	defer f.Close()
	fmt.Fprintln(f, item)
}
