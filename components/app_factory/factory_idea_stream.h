// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <stdbool.h>
#include <stddef.h>
#ifdef ESP_PLATFORM
#include "psa/crypto.h"
typedef psa_hash_operation_t factory_idea_stream_t;
static inline bool factory_idea_stream_begin(factory_idea_stream_t *s)
{
    *s = psa_hash_operation_init();
    return psa_crypto_init() == PSA_SUCCESS && psa_hash_setup(s, PSA_ALG_SHA_256) == PSA_SUCCESS;
}
static inline bool factory_idea_stream_update(factory_idea_stream_t *s, const void *data, size_t size)
{
    return psa_hash_update(s, data, size) == PSA_SUCCESS;
}
static inline void factory_idea_stream_abort(factory_idea_stream_t *s) { psa_hash_abort(s); }
static inline bool factory_idea_stream_end(factory_idea_stream_t *s, unsigned char digest[32])
{
    size_t size = 0;
    return psa_hash_finish(s, digest, 32, &size) == PSA_SUCCESS && size == 32;
}
#else
#include <openssl/evp.h>
typedef EVP_MD_CTX *factory_idea_stream_t;
static inline bool factory_idea_stream_begin(factory_idea_stream_t *s)
{
    *s = EVP_MD_CTX_new();
    return *s && EVP_DigestInit_ex(*s, EVP_sha256(), NULL) == 1;
}
static inline bool factory_idea_stream_update(factory_idea_stream_t *s, const void *data, size_t size)
{
    return EVP_DigestUpdate(*s, data, size) == 1;
}
static inline void factory_idea_stream_abort(factory_idea_stream_t *s)
{
    EVP_MD_CTX_free(*s); *s = NULL;
}
static inline bool factory_idea_stream_end(factory_idea_stream_t *s, unsigned char digest[32])
{
    unsigned size = 0;
    return EVP_DigestFinal_ex(*s, digest, &size) == 1 && size == 32;
}
#endif

static inline bool factory_idea_stream_finish(factory_idea_stream_t *s, char hex[65])
{
    unsigned char digest[32];
    const bool ok = factory_idea_stream_end(s, digest);
    factory_idea_stream_abort(s);
    if (ok) {
        static const char digits[] = "0123456789abcdef";
        for (size_t i = 0; i < 32; ++i) {
            hex[i * 2] = digits[digest[i] >> 4];
            hex[i * 2 + 1] = digits[digest[i] & 15];
        }
        hex[64] = 0;
    }
    return ok;
}
