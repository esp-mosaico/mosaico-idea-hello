// SPDX-License-Identifier: Apache-2.0
#pragma once
#include "sdkconfig.h"
#include "psa/crypto_config.h"

/* The pinned IDF clears RSA key types but leaves this default capability set.
 * Use TF-PSA's native configuration hook without changing the shared SDK. */
#if !defined(CONFIG_MBEDTLS_RSA_C)
#undef PSA_WANT_ALG_RSA_PSS
#endif
