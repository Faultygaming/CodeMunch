local M = {}

M.EPSILON = 1e-9

--- Rounds to the nearest integer.
function M.round(x)
  return math.floor(x + 0.5)
end

function M.lerp(a, b, t)
  return a + (b - a) * t
end

return M
