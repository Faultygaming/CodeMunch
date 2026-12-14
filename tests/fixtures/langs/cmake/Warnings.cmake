function(demo_warnings target)
  target_compile_options(${target} PRIVATE -Wall)
endfunction()

function(demo_warnings target)
  message(STATUS "second definition wins")
endfunction()
