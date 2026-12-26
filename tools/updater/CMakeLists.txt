cmake_minimum_required(VERSION 3.16)
project(gd-nas-updater C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)

add_executable(updater updater.c)

if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(updater PRIVATE -Wall -Wextra -O2)
endif()
