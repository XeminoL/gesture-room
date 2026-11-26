#include <cstdio>
#include <fstream>
#include <sstream>
#include <string>

#include "classifier.h"

int main(int argc, char **argv) {
  for (int index = 1; index < argc; index++) {
    std::ifstream file(argv[index]);
    std::string line;
    std::getline(file, line);
    clearGesture();
    while (std::getline(file, line)) {
      std::stringstream fields(line);
      std::string field;
      std::getline(fields, field, ',');
      float values[CLASSIFIER_AXES];
      for (size_t axis = 0; axis < CLASSIFIER_AXES; axis++) {
        std::getline(fields, field, ',');
        values[axis] = std::stof(field);
      }
      addGestureSample(values);
    }
    Classification result = classifyGesture();
    std::printf("%s,%d,%.6f\n", argv[index], result.label, result.confidence);
  }
  return 0;
}
