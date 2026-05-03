#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static pthread_mutex_t parser_lock = PTHREAD_MUTEX_INITIALIZER;

int parse_request(const char *input) {
    char buf[32];
    char *ptr = malloc(64);

    pthread_mutex_lock(&parser_lock);
    strcpy(buf, input);
    if (input == NULL) {
        return -1;
    }

    sprintf(buf, "REQ:%s", input);
    puts(buf);
    return ptr != NULL;
}

