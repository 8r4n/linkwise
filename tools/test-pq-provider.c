/* Disposable, one-shot TLS peer for test-pq-provider.py. No station access.
 * stdin/stdout are the virtual modem DATA socket, fd 3+ is a private control
 * socket. Only fixed synthetic application records pass over the latter. */
#define _POSIX_C_SOURCE 200809L
#include <openssl/err.h>
#include <openssl/ssl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define CHECK(expr) do { if (!(expr)) { \
    fprintf(stderr, "test peer failed at line %d: %s\n", __LINE__, #expr); \
    ERR_print_errors_fp(stderr); exit(1); } } while (0)

static const unsigned char protocol[] = "linkwise-chat/3";
static const char group[] = "SecP256r1MLKEM768";
static const char cipher[] = "TLS_AES_256_GCM_SHA384";

static int alpn(SSL *ssl, const unsigned char **out, unsigned char *len,
                const unsigned char *in, unsigned int n, void *arg) {
    (void)ssl;
    (void)arg;
    if (n != sizeof(protocol) || in[0] != sizeof(protocol) - 1 ||
        memcmp(in + 1, protocol, sizeof(protocol) - 1))
        return SSL_TLSEXT_ERR_ALERT_FATAL;
    *out = protocol;
    *len = sizeof(protocol) - 1;
    return SSL_TLSEXT_ERR_OK;
}

/* Compare the exact raw SPKIs seen by the handshake callback against
 * SHA-256 pins derived independently from the two test certificates. */
static unsigned char pins[2][32];
static unsigned keys_seen, signatures_seen;

static void pin(unsigned direction, EVP_PKEY *key) {
    unsigned char *der = NULL;
    int n = i2d_PUBKEY(key, &der);
    CHECK(n > 0 && EVP_Digest(der, n, pins[direction], NULL, EVP_sha256(), NULL));
    OPENSSL_free(der);
}

static size_t u24(const unsigned char *p) {
    return ((size_t)p[0] << 16) | ((size_t)p[1] << 8) | p[2];
}

static void observe(int sending, int version, int type, const void *buf,
                    size_t length, SSL *ssl, void *arg) {
    const unsigned char *p = buf;
    (void)version;
    (void)ssl;
    (void)arg;
    if (type != SSL3_RT_HANDSHAKE || !length) return;
    CHECK(sending == 0 || sending == 1);
    unsigned flag = 1u << sending;
    if (p[0] == SSL3_MT_CERTIFICATE) {
        unsigned char hash[32];
        CHECK(!(keys_seen & flag));
        CHECK(length >= 13 && !p[4] && u24(p + 5) == length - 8);
        size_t n = u24(p + 8);
        CHECK(n <= length - 13);
        size_t extensions = ((size_t)p[11 + n] << 8) | p[12 + n];
        CHECK(n + extensions == length - 13);
        CHECK(EVP_Digest(p + 11, n, hash, NULL, EVP_sha256(), NULL));
        CHECK(!CRYPTO_memcmp(hash, pins[sending], sizeof(hash)));
        keys_seen |= flag;
    } else if (p[0] == SSL3_MT_CERTIFICATE_VERIFY) {
        CHECK(length == 8 + 3309 && p[4] == 9 && p[5] == 5);
        CHECK(!(signatures_seen & flag));
        signatures_seen |= flag;
    }
}

/* Move complete DATA fragments between the memory BIOs and the loopback
 * host. This is a test for the TLS and application protocol, without ARQ. */
static void flush_tls(SSL *ssl) {
    unsigned char buf[2304];
    BIO *out = SSL_get_wbio(ssl);
    while (BIO_ctrl_pending(out)) {
        int n = BIO_read(out, buf, sizeof(buf));
        CHECK(n > 0 && printf("%d ", n + 4) > 0);
        CHECK(fwrite("\0LW3", 1, 4, stdout) == 4);
        CHECK(fwrite(buf, 1, n, stdout) == (size_t)n);
    }
    CHECK(fflush(stdout) == 0);
}

static void receive_tls(SSL *ssl, int rc) {
    int error = SSL_get_error(ssl, rc);
    flush_tls(ssl);
    CHECK(error == SSL_ERROR_WANT_READ);
    unsigned char buf[2308];
    int n = 0;
    for (int i = 0;; ++i) {
        int c = getchar();
        if (c == ' ') break;
        CHECK(i < 4 && c >= '0' && c <= '9');
        n = 10 * n + c - '0';
    }
    CHECK(n > 4 && n <= (int)sizeof(buf));
    CHECK(fread(buf, 1, n, stdin) == (size_t)n && !memcmp(buf, "\0LW3", 4));
    CHECK(BIO_write(SSL_get_rbio(ssl), buf + 4, n - 4) == n - 4);
}

static void read_tls(SSL *ssl, unsigned char *p, size_t n) {
    while (n) {
        int count = SSL_read(ssl, p, (int)n);
        if (count <= 0) {
            receive_tls(ssl, count);
        } else {
            p += count;
            n -= count;
        }
    }
}

static void write_tls(SSL *ssl, const unsigned char *p, size_t n) {
    CHECK(SSL_write(ssl, p, (int)n) == (int)n);
    flush_tls(ssl);
}

/* This test exchanges fixed-size v3 statements. The Python driver checks
 * every byte of the unsigned statement and verifies its signature. */
static void statement(SSL *ssl, FILE *control) {
    unsigned char buf[4382];
    unsigned char head[6] = {0};
    read_tls(ssl, head, 5);
    size_t n = (size_t)atoi((const char *)head);
    CHECK(n >= 3358 && n <= sizeof(buf) && head[4] == ' ');
    read_tls(ssl, buf, n);
    CHECK(fwrite(head, 1, 5, control) == 5 && fwrite(buf, 1, n, control) == n);
    CHECK(fflush(control) == 0);
}

static void bind_roles(SSL *ssl, int caller, int wrong_role, FILE *control) {
    unsigned char context[256], a[32], b[32], got[32], value[32], id[32];
    FILE *f = fopen("context.bin", "rb");
    CHECK(f);
    size_t n = fread(context, 1, sizeof(context), f);
    CHECK(n && feof(f) && fclose(f) == 0);
    const char *labels[] = {"EXPORTER-Linkwise-chat-responder",
                            "EXPORTER-Linkwise-chat-caller",
                            "EXPORTER-Linkwise-chat-v3-session-id"};
    CHECK(SSL_export_keying_material(ssl, a, 32, labels[caller], strlen(labels[caller]), context, n, 1));
    CHECK(SSL_export_keying_material(ssl, b, 32, labels[!caller], strlen(labels[!caller]), context, n, 1));
    CHECK(SSL_export_keying_material(ssl, value, 32, labels[2], strlen(labels[2]), context, n, 1));
    /* Replay the opposite role's exporter in the binding negative control. */
    const unsigned char *binding = wrong_role ? b : a;
    if (caller) write_tls(ssl, binding, 32);
    if (!caller || !wrong_role) {
        read_tls(ssl, got, sizeof(got));
        CHECK(!CRYPTO_memcmp(b, got, sizeof(got)));
    }
    if (!caller) write_tls(ssl, binding, 32);
    if (wrong_role) return;
    CHECK(EVP_Digest(value, sizeof(value), id, NULL, EVP_sha256(), NULL));
    CHECK(fwrite(id, 1, sizeof(id), control) == sizeof(id) && fflush(control) == 0);
}

int main(int argc, char **argv) {
    CHECK(argc == 4);
    alarm(60);
    int caller = !strcmp(argv[1], "caller");
    CHECK(caller || !strcmp(argv[1], "responder"));
    int wrong_binding = !strcmp(argv[3], "binding");
    int normal = !strcmp(argv[3], "positive");
    CHECK(normal || wrong_binding || !strcmp(argv[3], "role") || !strcmp(argv[3], "ack"));
    FILE *control = fdopen(atoi(argv[2]), "r+");
    CHECK(control);
    SSL_CTX *ctx = SSL_CTX_new(TLS_method());
    CHECK(ctx && SSL_CTX_dane_enable(ctx) > 0);
    CHECK(SSL_CTX_set_min_proto_version(ctx, TLS1_3_VERSION));
    CHECK(SSL_CTX_set_max_proto_version(ctx, TLS1_3_VERSION));
    CHECK(SSL_CTX_set_ciphersuites(ctx, cipher));
    CHECK(SSL_CTX_set1_groups_list(ctx, group));
    CHECK(SSL_CTX_set1_sigalgs_list(ctx, "mldsa65"));
    unsigned char type = TLSEXT_cert_type_rpk;
    CHECK(SSL_CTX_set1_server_cert_type(ctx, &type, 1));
    CHECK(SSL_CTX_set1_client_cert_type(ctx, &type, 1));
    CHECK(SSL_CTX_use_certificate_file(ctx, "BB2BB.pem", SSL_FILETYPE_PEM));
    CHECK(SSL_CTX_use_PrivateKey_file(ctx, "BB2BB.key", SSL_FILETYPE_PEM));
    CHECK(SSL_CTX_check_private_key(ctx));
    SSL_CTX_set_verify(ctx, SSL_VERIFY_PEER | SSL_VERIFY_FAIL_IF_NO_PEER_CERT, NULL);
    SSL_CTX_set_msg_callback(ctx, observe);
    SSL_CTX_set_alpn_select_cb(ctx, alpn, NULL);
    CHECK(SSL_CTX_set_num_tickets(ctx, 0));
    CHECK(SSL_CTX_set_max_early_data(ctx, 0));
    SSL *ssl = SSL_new(ctx);
    CHECK(ssl && SSL_dane_enable(ssl, caller ? "aa1aa.radio.linkwise.invalid" : NULL) > 0);
    FILE *f = fopen("AA1AA.pem", "rb");
    CHECK(f);
    X509 *peer = PEM_read_X509(f, NULL, NULL, NULL);
    CHECK(peer && fclose(f) == 0);
    EVP_PKEY *expected = X509_get0_pubkey(peer);
    CHECK(expected && SSL_add_expected_rpk(ssl, expected));
    pin(0, expected);
    CHECK(SSL_get_certificate(ssl));
    pin(1, X509_get0_pubkey(SSL_get_certificate(ssl)));
    BIO *in = BIO_new(BIO_s_mem()), *out = BIO_new(BIO_s_mem());
    CHECK(in && out);
    SSL_set_bio(ssl, in, out);
    if (caller) {
        unsigned char offer[sizeof(protocol)] = {sizeof(protocol) - 1};
        memcpy(offer + 1, protocol, sizeof(protocol) - 1);
        CHECK(!SSL_set_alpn_protos(ssl, offer, sizeof(offer)));
        SSL_set_connect_state(ssl);
    } else {
        SSL_set_accept_state(ssl);
    }
    int rc;
    while ((rc = SSL_do_handshake(ssl)) != 1) receive_tls(ssl, rc);
    flush_tls(ssl);
    CHECK(keys_seen == 3 && signatures_seen == 3);
    CHECK(SSL_version(ssl) == TLS1_3_VERSION && !SSL_session_reused(ssl));
    CHECK(SSL_get_early_data_status(ssl) == SSL_EARLY_DATA_NOT_SENT);
    CHECK(!strcmp(SSL_get_cipher_name(ssl), cipher));
    CHECK(SSL_get0_group_name(ssl) && !strcmp(SSL_get0_group_name(ssl), group));
    CHECK(SSL_get_negotiated_server_cert_type(ssl) == type);
    CHECK(SSL_get_negotiated_client_cert_type(ssl) == type);
    CHECK(SSL_get_verify_result(ssl) == X509_V_OK);
    CHECK(SSL_get0_peer_rpk(ssl) && EVP_PKEY_eq(expected, SSL_get0_peer_rpk(ssl)) == 1);
    const unsigned char *selected;
    unsigned int length;
    SSL_get0_alpn_selected(ssl, &selected, &length);
    CHECK(length == sizeof(protocol) - 1 && !memcmp(selected, protocol, length));

    bind_roles(ssl, caller, wrong_binding, control);
    if (!wrong_binding) {
        statement(ssl, control);
        unsigned char response[4387];
        size_t n = fread(response, 1, sizeof(response), control);
        CHECK(n >= 3363 && feof(control) && !ferror(control));
        write_tls(ssl, response, n);
        if (normal) statement(ssl, control);
    }
    CHECK(!SSL_pending(ssl));
    fclose(control);
    X509_free(peer);
    SSL_free(ssl);
    SSL_CTX_free(ctx);
    return 0;
}
