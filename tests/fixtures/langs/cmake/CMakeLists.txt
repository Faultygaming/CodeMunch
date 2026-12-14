cmake_minimum_required(VERSION 3.20)
project(demo C CXX)

include(CTest)
include("${CMAKE_CURRENT_LIST_DIR}/cmake/Warnings.cmake")

# Adds an executable with the shared warning flags.
function(demo_add_tool name)
  add_executable(${name} ${ARGN})
  demo_warnings(${name})
endfunction()

macro(demo_option var default)
  option(${var} "demo option" ${default})
endmacro()

if(WIN32)
  function(demo_win_resources target)
  endfunction()
elseif(APPLE)
  function(demo_bundle target)
  endfunction()
else()
  macro(demo_unix_flags)
  endmacro()
endif()

set(DEMO_VERSION 1.2)
demo_add_tool(demo main.c)
