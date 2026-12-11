CXX ?= c++
CXXFLAGS ?= -O3 -DNDEBUG
BUILD := .lake/build

.PHONY: native
native: $(BUILD)/bin/explore-cpp $(BUILD)/lib/liblevin.so

$(BUILD)/bin/explore-cpp: native/explore.cpp
	@mkdir -p $(@D)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -std=c++20 -Wall -Wextra $< -o $@

$(BUILD)/lib/liblevin.so: native/search.cpp native/proofshape.hpp
	@mkdir -p $(@D)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -std=c++20 -Wall -Wextra -fPIC -shared $< -o $@
