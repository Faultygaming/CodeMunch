local json = require("dkjson")
local util = require "inventory.util"

local Inventory = {}
Inventory.__index = Inventory

MAX_SLOTS = 24
local DEFAULT_WEIGHT <const> = 1.5

--- Creates an empty inventory.
-- Slots start at zero.
function Inventory.new(owner)
  return setmetatable({ owner = owner, items = {} }, Inventory)
end

function Inventory:add(item)
  table.insert(self.items, item)
end

--[[ Total weight of all items. ]]
function Inventory:weight()
  local total = 0
  for _, item in ipairs(self.items) do
    total = total + (item.weight or DEFAULT_WEIGHT)
  end
  return total
end

local function clamp(v, lo, hi)
  return math.max(lo, math.min(hi, v))
end

Inventory.serialize = function(inv)
  return json.encode(inv.items)
end

local log = function(msg)
  print(util.prefix .. msg)
end

function describe(inv)
  log(#inv.items .. " items")
end

return Inventory
