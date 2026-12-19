; Terraform (HCL) (written for aic): each top-level block is a unit named by its last label (`resource "aws_instance" "web"`:
; web), or its type when it has none (`locals`); no calls (references are attribute paths)
(block (string_lit (template_literal) @name) . (block_start)) @definition.function
(block . (identifier) @name . (block_start)) @definition.function
