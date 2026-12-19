#include <x>
namespace ns {
class Foo {
public:
    void bar();
    int baz() { return 1; }
};
void Foo::bar() { baz(); }
}
int main() { ns::Foo f; f.bar(); }
