#pragma once
#include "return_path.h"

namespace probe {
bool startDisplay();
void draw(Return result, const char *network, unsigned seconds);
}
namespace probe { bool beginRows(); bool sendRow(const uint16_t *row); }
