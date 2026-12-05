cmake_minimum_required(VERSION 3.16)
project(verisight_jsoncpp_check LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(jsoncpp QUIET)

if(NOT jsoncpp_FOUND)
    include(FetchContent)
    set(JSONCPP_WITH_TESTS OFF CACHE BOOL "" FORCE)
    set(JSONCPP_WITH_POST_BUILD_UNITTEST OFF CACHE BOOL "" FORCE)
    set(JSONCPP_WITH_PKGCONFIG_SUPPORT OFF CACHE BOOL "" FORCE)
    set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
    set(BUILD_STATIC_LIBS ON CACHE BOOL "" FORCE)

    FetchContent_Declare(
        jsoncpp
        GIT_REPOSITORY https://github.com/open-source-parsers/jsoncpp.git
        GIT_TAG 1.9.6
    )
    FetchContent_MakeAvailable(jsoncpp)
endif()

add_executable(verisight_jsoncpp_check main.cpp)

if(TARGET JsonCpp::JsonCpp)
    target_link_libraries(verisight_jsoncpp_check PRIVATE JsonCpp::JsonCpp)
elseif(TARGET jsoncpp_static)
    target_link_libraries(verisight_jsoncpp_check PRIVATE jsoncpp_static)
else()
    target_link_libraries(verisight_jsoncpp_check PRIVATE jsoncpp_lib)
endif()
