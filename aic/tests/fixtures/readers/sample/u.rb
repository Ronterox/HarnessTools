module Util
  class Foo
    def initialize(x)
      @x = x
    end
    def self.make
      new(1)
    end
  end
end
