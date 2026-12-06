/* panel-lease: BananaOS helper. Takes DRM master on /dev/dri/card0, splits it into two leases, one per panel
 * (each: its connector, a CRTC and that CRTC's primary plane), and execs the given command with the lease fds
 * open and named in the environment:
 *   PANEL_LEASE_TOP     the top panel's lease fd    (DSI-2 by default, BANANA_TOP overrides)
 *   PANEL_LEASE_BOTTOM  the bottom panel's lease fd (DSI-1 by default, BANANA_BOTTOM overrides)
 * The card0 fd stays open in the command (not close-on-exec): the leases last as long as it does. Each program then
 * runs with LD_PRELOAD=/usr/lib/banana/banana-leaseshim.so and BANANA_DRM_LEASE_FD=<its fd>, which turns its
 * open("/dev/dri/card0") into that lease, so RetroArch and the companion each draw on one panel.
 *   panel-lease <command> [args...]
 */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <xf86drm.h>
#include <xf86drmMode.h>

static const char* ConnName(drmModeConnector* c, char* buf, size_t n) {
    snprintf(buf, n, "%s-%u", drmModeGetConnectorTypeName(c->connector_type), c->connector_type_id);
    return buf;
}

/* the CRTC the connector is driving now, else the first one its encoders allow that isn't taken */
static int PickCrtc(int fd, drmModeRes* res, drmModeConnector* c, uint32_t taken) {
    if (c->encoder_id) {
        drmModeEncoder* e = drmModeGetEncoder(fd, c->encoder_id);
        if (e) {
            uint32_t id = e->crtc_id;
            drmModeFreeEncoder(e);
            for (int i = 0; id && i < res->count_crtcs; i++)
                if (res->crtcs[i] == id && !(taken & (1u << i)))
                    return i;
        }
    }
    for (int k = 0; k < c->count_encoders; k++) {
        drmModeEncoder* e = drmModeGetEncoder(fd, c->encoders[k]);
        if (!e)
            continue;
        uint32_t possible = e->possible_crtcs;
        drmModeFreeEncoder(e);
        for (int i = 0; i < res->count_crtcs; i++)
            if ((possible & (1u << i)) && !(taken & (1u << i)))
                return i;
    }
    return -1;
}

static uint32_t PrimaryPlane(int fd, int crtcIndex) {
    drmModePlaneRes* pr = drmModeGetPlaneResources(fd);
    uint32_t found = 0;
    for (uint32_t i = 0; pr && !found && i < pr->count_planes; i++) {
        drmModePlane* p = drmModeGetPlane(fd, pr->planes[i]);
        if (!p)
            continue;
        if (p->possible_crtcs & (1u << crtcIndex)) {
            drmModeObjectProperties* props = drmModeObjectGetProperties(fd, p->plane_id, DRM_MODE_OBJECT_PLANE);
            for (uint32_t j = 0; props && j < props->count_props; j++) {
                drmModePropertyRes* pp = drmModeGetProperty(fd, props->props[j]);
                if (pp && !strcmp(pp->name, "type") && props->prop_values[j] == DRM_PLANE_TYPE_PRIMARY)
                    found = p->plane_id;
                drmModeFreeProperty(pp);
            }
            drmModeFreeObjectProperties(props);
        }
        drmModeFreePlane(p);
    }
    drmModeFreePlaneResources(pr);
    return found;
}

static int Lease(int fd, drmModeRes* res, const char* want, uint32_t* taken, const char* var) {
    char name[64];
    for (int i = 0; i < res->count_connectors; i++) {
        drmModeConnector* c = drmModeGetConnector(fd, res->connectors[i]);
        if (!c)
            continue;
        if (strcmp(ConnName(c, name, sizeof name), want)) {
            drmModeFreeConnector(c);
            continue;
        }
        const int ci = PickCrtc(fd, res, c, *taken);
        const uint32_t plane = ci >= 0 ? PrimaryPlane(fd, ci) : 0;
        if (ci < 0 || !plane) {
            fprintf(stderr, "panel-lease: %s: no free CRTC (%d) or primary plane\n", want, ci);
            drmModeFreeConnector(c);
            return -1;
        }
        uint32_t objs[3] = { c->connector_id, res->crtcs[ci], plane };
        uint32_t lessee = 0;
        const int lfd = drmModeCreateLease(fd, objs, 3, 0, &lessee); /* no O_CLOEXEC: the command inherits it */
        drmModeFreeConnector(c);
        if (lfd < 0) {
            fprintf(stderr, "panel-lease: %s: lease failed: %s\n", want, strerror(-lfd > 0 ? -lfd : errno));
            return -1;
        }
        *taken |= 1u << ci;
        char v[16];
        snprintf(v, sizeof v, "%d", lfd);
        setenv(var, v, 1);
        fprintf(stderr, "panel-lease: %s -> %s=%d (connector %u, crtc %u, plane %u, lessee %u)\n", want, var, lfd,
                objs[0], objs[1], objs[2], lessee);
        return lfd;
    }
    fprintf(stderr, "panel-lease: no connector %s\n", want);
    return -1;
}

int main(int argc, char** argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: panel-lease <command> [args...]\n");
        return 2;
    }
    const int fd = open("/dev/dri/card0", O_RDWR); /* kept open (no O_CLOEXEC) for as long as the command runs */
    if (fd < 0) {
        perror("panel-lease: /dev/dri/card0");
        return 1;
    }
    /* banana-ui dropped master for a program that takes both panels; it may take a moment */
    for (int i = 0; i < 50 && drmSetMaster(fd) != 0; i++)
        usleep(100000);
    if (!drmIsMaster(fd)) {
        fprintf(stderr, "panel-lease: not DRM master (another program holds the panels)\n");
        return 1;
    }
    drmSetClientCap(fd, DRM_CLIENT_CAP_UNIVERSAL_PLANES, 1);
    drmSetClientCap(fd, DRM_CLIENT_CAP_ATOMIC, 1);
    drmModeRes* res = drmModeGetResources(fd);
    if (!res) {
        fprintf(stderr, "panel-lease: no DRM resources\n");
        return 1;
    }
    const char* top = getenv("BANANA_TOP") ? getenv("BANANA_TOP") : "DSI-2";
    const char* bottom = getenv("BANANA_BOTTOM") ? getenv("BANANA_BOTTOM") : "DSI-1";
    uint32_t taken = 0;
    const int t = Lease(fd, res, top, &taken, "PANEL_LEASE_TOP");
    const int b = Lease(fd, res, bottom, &taken, "PANEL_LEASE_BOTTOM");
    drmModeFreeResources(res);
    if (t < 0 || b < 0)
        return 1;
    char v[16];
    snprintf(v, sizeof v, "%d", fd);
    setenv("PANEL_LEASE_MASTER", v, 1);
    execvp(argv[1], argv + 1);
    perror("panel-lease: exec");
    return 127;
}
