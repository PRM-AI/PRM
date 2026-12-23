/* 显卡显示通道：Direct3D 11 + DirectComposition。
 *
 * 画面先画进交换链，再用 Present 排队交给系统的桌面合成器，每帧注明显示几个刷新周期。
 * 队列里最多提前排好 GQ 帧，之后由系统按屏幕刷新逐帧换上，不需要本进程参与。
 * 启动时 CPU 很忙，本进程停顿一两百毫秒也不会影响屏幕上的动画。
 * 放大和圆角由显卡完成，CPU 只需合成 960x540 的画面和底部一条高清文字。
 * 任何一步不可用都返回 0，由调用者改用分层窗口方式。
 */
#define COBJMACROS
#define INITGUID
#include <initguid.h>
#include <d3d11.h>
#include <dxgi1_3.h>
#include <d3dcompiler.h>

#define GQ 12
DEFINE_GUID(IID_PrmDCompDevice, 0xc37ea93a, 0xe7aa, 0x450d, 0xb1, 0x6f, 0x97, 0x46, 0xcb, 0x04, 0x07, 0xf3);
/* DirectComposition 的头文件只支持 C++，这里按虚表位置调用用到的几个方法 */
#define VT(o, i) ((*(void ***)(o))[i])
#define DC_COMMIT(o) ((HRESULT (STDMETHODCALLTYPE *)(void *))VT(o, 3))(o)
#define DC_TARGET(o, h, t) ((HRESULT (STDMETHODCALLTYPE *)(void *, HWND, BOOL, void **))VT(o, 6))(o, h, TRUE, t)
#define DC_VISUAL(o, v) ((HRESULT (STDMETHODCALLTYPE *)(void *, void **))VT(o, 7))(o, v)
#define DC_ROOT(o, v) ((HRESULT (STDMETHODCALLTYPE *)(void *, void *))VT(o, 3))(o, v)
#define DC_CONTENT(o, u) ((HRESULT (STDMETHODCALLTYPE *)(void *, void *))VT(o, 15))(o, u)
#define REL(p) do { if (p) { IUnknown_Release((IUnknown *)(p)); (p) = NULL; } } while (0)

typedef struct {
    ID3D11Device *dev; ID3D11DeviceContext *ctx; IDXGISwapChain1 *sc; ID3D11RenderTargetView *rtv;
    ID3D11VertexShader *vs; ID3D11PixelShader *ps; ID3D11SamplerState *smp; ID3D11Buffer *cb;
    ID3D11Texture2D *tex[2]; ID3D11ShaderResourceView *srv[2];
    void *dcd, *dct, *dcv; int W, H, y0; double hz;
    double acc;                                         /* 已排队的刷新周期数 */
    UINT sid[256]; double sdue[256];                    /* 每次 Present 的编号与应当显示的周期 */
    int stats, have, base_ok, miss, hits; double base, drift; UINT lastpc; int mindepth;
} GPU;

static const char HLSL[] =
    "cbuffer C:register(b0){float4 a;float4 b;};Texture2D t0:register(t0);Texture2D t1:register(t1);SamplerState s:register(s0);"
    "float4 vs(uint i:SV_VertexID):SV_Position{return float4(i==1?3:-1,i==2?-3:1,0,1);}"
    "float4 ps(float4 p:SV_Position):SV_Target{"
    "float3 c=p.y<b.x?t0.SampleLevel(s,p.xy/a.xy,0).rgb:t1.Load(int3(p.x,p.y-b.x,0)).rgb;"
    "float2 d=max(a.z-p.xy,p.xy-(a.xy-a.z));float m=(d.x>0&&d.y>0)?saturate(a.z-length(d)+.5):1;m*=a.w;return float4(c*m,m);}";

static void gpu_close(GPU *g) {
    int i;
    if (g->ctx) ID3D11DeviceContext_ClearState(g->ctx);
    REL(g->dcv); REL(g->dct); REL(g->dcd);
    for (i = 0; i < 2; i++) { REL(g->srv[i]); REL(g->tex[i]); }
    REL(g->cb); REL(g->smp); REL(g->ps); REL(g->vs); REL(g->rtv); REL(g->sc);
    if (g->ctx) ID3D11DeviceContext_Flush(g->ctx);
    REL(g->ctx); REL(g->dev);
}
static HMODULE sysdll(const wchar_t *n) { return LoadLibraryExW(n, NULL, 0x800); }
static int gpu_shader(GPU *g, pD3DCompile comp, const char *fn, const char *prof) {
    ID3DBlob *b = NULL, *e = NULL; HRESULT r = comp(HLSL, sizeof(HLSL) - 1, NULL, NULL, NULL, fn, prof, 0, 0, &b, &e);
    if (SUCCEEDED(r) && b) r = prof[0] == 'v' ? ID3D11Device_CreateVertexShader(g->dev, ID3D10Blob_GetBufferPointer(b), ID3D10Blob_GetBufferSize(b), NULL, &g->vs)
                                              : ID3D11Device_CreatePixelShader(g->dev, ID3D10Blob_GetBufferPointer(b), ID3D10Blob_GetBufferSize(b), NULL, &g->ps);
    REL(b); REL(e); return SUCCEEDED(r);
}
/* 第一步（不需要窗口）：设备、着色器、纹理 */
static int gpu_device(GPU *g, int W, int H, int y0) {
    HMODULE d3d = sysdll(L"d3d11.dll"), dcl = sysdll(L"d3dcompiler_47.dll"); int i;
    PFN_D3D11_CREATE_DEVICE mk = d3d ? (PFN_D3D11_CREATE_DEVICE)(void *)GetProcAddress(d3d, "D3D11CreateDevice") : NULL;
    pD3DCompile comp = dcl ? (pD3DCompile)(void *)GetProcAddress(dcl, "D3DCompile") : NULL;
    D3D11_TEXTURE2D_DESC td; D3D11_SAMPLER_DESC sd; D3D11_BUFFER_DESC bd;
    static const D3D_FEATURE_LEVEL fl[] = { D3D_FEATURE_LEVEL_11_0, D3D_FEATURE_LEVEL_10_1, D3D_FEATURE_LEVEL_10_0 };
    memset(g, 0, sizeof(*g)); g->W = W; g->H = H; g->y0 = y0; g->mindepth = 99;
    if (!mk || !comp) return 0;
    if (FAILED(mk(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, D3D11_CREATE_DEVICE_BGRA_SUPPORT, fl, 3, D3D11_SDK_VERSION, &g->dev, NULL, &g->ctx))) return 0;
    if (!gpu_shader(g, comp, "vs", "vs_4_0") || !gpu_shader(g, comp, "ps", "ps_4_0")) return 0;
    for (i = 0; i < 2; i++) {
        memset(&td, 0, sizeof(td)); td.Width = i ? W : BW; td.Height = i ? H - y0 : BH; td.MipLevels = td.ArraySize = 1; td.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        td.SampleDesc.Count = 1; td.Usage = D3D11_USAGE_DYNAMIC; td.BindFlags = D3D11_BIND_SHADER_RESOURCE; td.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        if (FAILED(ID3D11Device_CreateTexture2D(g->dev, &td, NULL, &g->tex[i]))) return 0;
        if (FAILED(ID3D11Device_CreateShaderResourceView(g->dev, (ID3D11Resource *)g->tex[i], NULL, &g->srv[i]))) return 0;
    }
    memset(&sd, 0, sizeof(sd)); sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR; sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP; sd.ComparisonFunc = D3D11_COMPARISON_NEVER;
    if (FAILED(ID3D11Device_CreateSamplerState(g->dev, &sd, &g->smp))) return 0;
    memset(&bd, 0, sizeof(bd)); bd.ByteWidth = 32; bd.Usage = D3D11_USAGE_DEFAULT; bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    return SUCCEEDED(ID3D11Device_CreateBuffer(g->dev, &bd, NULL, &g->cb));
}
/* 第二步：交换链挂到窗口上 */
static int gpu_attach(GPU *g, HWND h, double hz) {
    IDXGIDevice1 *xd = NULL; IDXGIAdapter *ad = NULL; IDXGIFactory2 *fa = NULL; DXGI_SWAP_CHAIN_DESC1 sd; int ok = 0;
    ID3D11Texture2D *bb = NULL; HMODULE dcl = sysdll(L"dcomp.dll");
    HRESULT (WINAPI *mk)(IDXGIDevice *, REFIID, void **) = dcl ? (void *)GetProcAddress(dcl, "DCompositionCreateDevice") : NULL;
    g->hz = hz;
    if (FAILED(ID3D11Device_QueryInterface(g->dev, &IID_IDXGIDevice1, (void **)&xd))) goto end;
    if (FAILED(IDXGIDevice1_GetAdapter(xd, &ad)) || FAILED(IDXGIAdapter_GetParent(ad, &IID_IDXGIFactory2, (void **)&fa))) goto end;
    IDXGIDevice1_SetMaximumFrameLatency(xd, GQ); IDXGIDevice1_SetGPUThreadPriority(xd, 5);
    memset(&sd, 0, sizeof(sd)); sd.Width = g->W; sd.Height = g->H; sd.Format = DXGI_FORMAT_B8G8R8A8_UNORM; sd.SampleDesc.Count = 1;
    sd.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT; sd.BufferCount = GQ + 2; sd.Scaling = DXGI_SCALING_STRETCH;
    sd.SwapEffect = DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL; sd.AlphaMode = DXGI_ALPHA_MODE_PREMULTIPLIED;
#ifdef PRM_HWND_SWAP                                    /* 仅供在没有 DirectComposition 的测试环境里看画面 */
    sd.AlphaMode = DXGI_ALPHA_MODE_UNSPECIFIED; (void)mk;
    if (FAILED(IDXGIFactory2_CreateSwapChainForHwnd(fa, (IUnknown *)g->dev, h, &sd, NULL, NULL, &g->sc))) goto end;
#else
    if (!mk || FAILED(IDXGIFactory2_CreateSwapChainForComposition(fa, (IUnknown *)g->dev, &sd, NULL, &g->sc))) goto end;
    if (FAILED(mk((IDXGIDevice *)xd, &IID_PrmDCompDevice, &g->dcd)) || FAILED(DC_TARGET(g->dcd, h, &g->dct)) || FAILED(DC_VISUAL(g->dcd, &g->dcv))) goto end;
    if (FAILED(DC_CONTENT(g->dcv, g->sc)) || FAILED(DC_ROOT(g->dct, g->dcv)) || FAILED(DC_COMMIT(g->dcd))) goto end;
#endif
    if (FAILED(IDXGISwapChain1_GetBuffer(g->sc, 0, &IID_ID3D11Texture2D, (void **)&bb))) goto end;
    ok = SUCCEEDED(ID3D11Device_CreateRenderTargetView(g->dev, (ID3D11Resource *)bb, NULL, &g->rtv));
end:
    REL(bb); REL(fa); REL(ad); REL(xd); return ok;
}
static int gpu_upload(GPU *g, int i, const uint32_t *src, int w, int h) {
    D3D11_MAPPED_SUBRESOURCE m; int y;
    if (FAILED(ID3D11DeviceContext_Map(g->ctx, (ID3D11Resource *)g->tex[i], 0, D3D11_MAP_WRITE_DISCARD, 0, &m))) return 0;
    for (y = 0; y < h; y++) memcpy((char *)m.pData + (size_t)y * m.RowPitch, src + (size_t)y * w, (size_t)w * 4);
    ID3D11DeviceContext_Unmap(g->ctx, (ID3D11Resource *)g->tex[i], 0); return 1;
}
/* 向系统查询已经显示到第几帧，和计划对比：晚了几个刷新周期就是真实的掉帧 */
static void gpu_stats(GPU *g) {
    DXGI_FRAME_STATISTICS s; UINT last = 0; int i;
    if (FAILED(IDXGISwapChain1_GetFrameStatistics(g->sc, &s)) || !s.PresentCount) return;
    g->stats = 1;
    if (SUCCEEDED(IDXGISwapChain1_GetLastPresentCount(g->sc, &last)) && g->have > GQ && (int)(last - s.PresentCount) < g->mindepth) g->mindepth = (int)(last - s.PresentCount);
    if (g->base_ok && s.PresentCount == g->lastpc) return;
    i = s.PresentCount & 255; if (g->sid[i] != s.PresentCount) return;
    g->lastpc = s.PresentCount;
    if (!g->base_ok) { g->base = s.PresentRefreshCount - g->sdue[i]; g->base_ok = 1; return; }
    { double d = s.PresentRefreshCount - g->sdue[i] - g->base; if (d > g->drift + .5) { g->hits++; g->miss += (int)(d - g->drift + .5); g->drift = d; } }
}
/* 画一帧并排队，显示 n 个刷新周期 */
static int gpu_frame(GPU *g, const uint32_t *base, const uint32_t *strip, float radius, float fade, int n) {
    float cb[8] = { (float)g->W, (float)g->H, radius, fade, (float)g->y0, 0, 0, 0 }; D3D11_VIEWPORT vp = { 0, 0, (float)g->W, (float)g->H, 0, 1 }; UINT id = 0;
    if (!gpu_upload(g, 0, base, BW, BH) || !gpu_upload(g, 1, strip, g->W, g->H - g->y0)) return 0;
    ID3D11DeviceContext_UpdateSubresource(g->ctx, (ID3D11Resource *)g->cb, 0, NULL, cb, 0, 0);
    while (n > 0) {
        int k = n > 4 ? 3 : n; HRESULT r;
        ID3D11DeviceContext_OMSetRenderTargets(g->ctx, 1, &g->rtv, NULL); ID3D11DeviceContext_RSSetViewports(g->ctx, 1, &vp);
        ID3D11DeviceContext_IASetPrimitiveTopology(g->ctx, D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ID3D11DeviceContext_VSSetShader(g->ctx, g->vs, NULL, 0); ID3D11DeviceContext_PSSetShader(g->ctx, g->ps, NULL, 0);
        ID3D11DeviceContext_PSSetConstantBuffers(g->ctx, 0, 1, &g->cb); ID3D11DeviceContext_PSSetShaderResources(g->ctx, 0, 2, g->srv); ID3D11DeviceContext_PSSetSamplers(g->ctx, 0, 1, &g->smp);
        ID3D11DeviceContext_Draw(g->ctx, 3, 0);
        r = IDXGISwapChain1_Present(g->sc, k, 0); if (FAILED(r)) return 0;
        if (SUCCEEDED(IDXGISwapChain1_GetLastPresentCount(g->sc, &id))) { g->sid[id & 255] = id; g->sdue[id & 255] = g->acc; g->have++; }
        g->acc += k; n -= k;
    }
    gpu_stats(g); return 1;
}
