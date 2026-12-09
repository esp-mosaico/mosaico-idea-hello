// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stddef.h>
#include "factory_backend.h"

int factory_format_snapshot(const factory_snapshot_t *state, char *out, size_t capacity);
int factory_format_idea_snapshot(const factory_idea_state_t *state, uint32_t elapsed_ms,
                                 char *out, size_t capacity);
void factory_diagnostics_register(void);
/* A busy RPC executor retains ownership; retry before stopping the backend. */
int factory_diagnostics_unregister(void);
