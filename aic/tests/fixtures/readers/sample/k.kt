package a
class Foo(val x: Int) {
    fun bar(): Int = x
}
fun top() { Foo(1).bar() }
