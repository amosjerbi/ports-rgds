/* panel-shot: saves what a panel shows as a binary PPM (QA; root, no DRM master needed).
 *   panel-shot <connector, e.g. DSI-1> <out.ppm>
 * Reads the CRTC's scanout framebuffer (GETFB2 handle -> dma-buf -> mmap). Linear XRGB/ARGB8888 or RGB565 only. */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <drm_fourcc.h>

int main(int argc, char** argv) {
    if (argc < 3) { fprintf(stderr, "usage: panel-shot <connector> <out.ppm>\n"); return 2; }
    int fd = open("/dev/dri/card0", O_RDWR | O_CLOEXEC);
    if (fd < 0) { perror("card0"); return 1; }
    drmModeRes* res = drmModeGetResources(fd);
    uint32_t crtc = 0;
    for (int i = 0; res && i < res->count_connectors && !crtc; i++) {
        drmModeConnector* c = drmModeGetConnector(fd, res->connectors[i]);
        char n[64];
        snprintf(n, sizeof n, "%s-%u", drmModeGetConnectorTypeName(c->connector_type), c->connector_type_id);
        if (!strcmp(n, argv[1]) && c->encoder_id) {
            drmModeEncoder* e = drmModeGetEncoder(fd, c->encoder_id);
            if (e) { crtc = e->crtc_id; drmModeFreeEncoder(e); }
        }
        drmModeFreeConnector(c);
    }
    if (!crtc) { fprintf(stderr, "%s: not lit\n", argv[1]); return 1; }
    drmModeCrtc* cr = drmModeGetCrtc(fd, crtc);
    if (!cr || !cr->buffer_id) { fprintf(stderr, "%s: no framebuffer\n", argv[1]); return 1; }
    drmModeFB2* fb = drmModeGetFB2(fd, cr->buffer_id);
    if (!fb || !fb->handles[0]) { fprintf(stderr, "no fb handle (root needed)\n"); return 1; }
    fprintf(stderr, "%s: fb %u %ux%u format %.4s modifier 0x%llx pitch %u\n", argv[1], cr->buffer_id, fb->width,
            fb->height, (char*)&fb->pixel_format, (unsigned long long)fb->modifier, fb->pitches[0]);
    if (fb->modifier != DRM_FORMAT_MOD_LINEAR && fb->modifier != DRM_FORMAT_MOD_INVALID) {
        fprintf(stderr, "not a linear buffer\n"); return 1;
    }
    int bpp = (fb->pixel_format == DRM_FORMAT_RGB565) ? 2 : 4;
    size_t size = (size_t)fb->pitches[0] * fb->height + fb->offsets[0];
    void* map = MAP_FAILED;
    int dfd = -1;
    if (drmPrimeHandleToFD(fd, fb->handles[0], O_RDONLY | O_CLOEXEC, &dfd) == 0)
        map = mmap(NULL, size, PROT_READ, MAP_SHARED, dfd, 0);
    if (map == MAP_FAILED) {
        struct drm_mode_map_dumb md = { .handle = fb->handles[0] };
        if (drmIoctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &md) == 0)
            map = mmap(NULL, size, PROT_READ, MAP_SHARED, fd, md.offset);
    }
    if (map == MAP_FAILED) { perror("mmap"); return 1; }
    FILE* f = fopen(argv[2], "wb");
    fprintf(f, "P6\n%u %u\n255\n", fb->width, fb->height);
    const uint8_t* base = (const uint8_t*)map + fb->offsets[0];
    for (uint32_t y = 0; y < fb->height; y++) {
        const uint8_t* row = base + (size_t)y * fb->pitches[0];
        for (uint32_t x = 0; x < fb->width; x++) {
            uint8_t px[3];
            if (bpp == 4) {
                uint32_t v; memcpy(&v, row + x * 4, 4);
                if (fb->pixel_format == DRM_FORMAT_XBGR8888 || fb->pixel_format == DRM_FORMAT_ABGR8888)
                    { px[0] = v; px[1] = v >> 8; px[2] = v >> 16; }
                else { px[0] = v >> 16; px[1] = v >> 8; px[2] = v; }
            } else {
                uint16_t v; memcpy(&v, row + x * 2, 2);
                px[0] = (v >> 11) << 3; px[1] = ((v >> 5) & 63) << 2; px[2] = (v & 31) << 3;
            }
            fwrite(px, 1, 3, f);
        }
    }
    fclose(f);
    return 0;
}
