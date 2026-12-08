local record Point
   x: number
   y: number
end
local enum Color
   "red"
   "green"
end
local interface Shape
   area: function(): number
end
global type Alias = Point
local type T = {string:number}
local function f<T>(a: T, ...: any): {T}, boolean
   local p = a as Point
   if p is Point then return {p}, true end
   return {}, false
end
global g: integer = 1
for i = 1, 10 do end
