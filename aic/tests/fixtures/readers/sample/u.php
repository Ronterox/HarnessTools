<?php
namespace App;
function helper($x) { return $x; }
class User {
    public function name() { return helper(1); }
}
