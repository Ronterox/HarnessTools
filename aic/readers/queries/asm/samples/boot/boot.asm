; a boot sector (NASM)
[org 0x7c00]

section .text
global _start

_start:
    mov bx, HELLO
    call print
    call print_nl
    jmp $

print:
    pusha
.loop:
    mov al, [bx]
    cmp al, 0
    je .done
    int 0x10
    inc bx
    jmp .loop
.done:
    popa
    ret

print_nl:
    pusha
    mov al, 0x0a
    int 0x10
    popa
    ret

%macro exit 1
    mov eax, 1
    mov ebx, %1
    int 0x80
%endmacro

section .data
HELLO: db 'Hello', 0
