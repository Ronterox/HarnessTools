use std::io;

#[derive(Debug)]
struct Point { x: i32 }

impl Point {
    fn new() -> Point { Point { x: 1 } }
    fn area(&self) -> i32 {
        self.x
    }
}

fn main() {
    let p = Point::new();
    p.area();
}

#[test]
fn it_works() {
    main();
}
