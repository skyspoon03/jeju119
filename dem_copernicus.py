# -*- coding: utf-8 -*-
"""
[2026-10-15] 해외 서버(Render 등)용 높이 지도 만들기 — 유럽우주국 Copernicus DEM (30m)

  왜 따로 만드나요?
    국토지리정보원 높이 자료는 '측량성과'라서 허가 없이 해외 서버에 올리면 안 돼요 (공간정보관리법 제16조).
    그래서 해외 서버에서는 누구나 무료로 쓸 수 있는 Copernicus DEM(GLO-30)을 대신 씁니다.
    (한국 서버로 옮기면 dem_prepare.py 로 국토지리정보원 자료를 쓰면 됨)

  Copernicus DEM 은 건물·나무 높이까지 들어간 '겉면 높이'라서,
  도시에서는 아파트가 언덕처럼 보일 수 있어요. 그래서 좁은 튀어나온 부분(약 210m보다 좁은 것)을 깎아내고
  살짝 부드럽게 만든 뒤 저장합니다. 큰 언덕·오름·한라산 경사는 그대로 남아요.

  출처 표기: © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018
             provided under COPERNICUS by the European Union and ESA; all rights reserved.

사용법:  python dem_copernicus.py [저장할 폴더]   (Dockerfile 이 서버를 만들 때 자동으로 실행)
"""
import os, sys, io, urllib.request

TILE = "Copernicus_DSM_COG_10_N33_00_E126_00_DEM"      # 위도 33~34, 경도 126~127 (제주 본섬·우도·마라도 포함)
URL = f"https://copernicus-dem-30m.s3.amazonaws.com/{TILE}/{TILE}.tif"
BBOX = (33.08, 33.62, 126.08, 127.00)                    # 남, 북, 서, 동 — 제주만 잘라서 저장
OPEN_PX = 7          # 이보다 좁게 튀어나온 것(건물·나무 숲)은 깎아냄 (7칸 ≈ 210m)
SMOOTH_SIGMA = 1.0   # 살짝 부드럽게
NODATA_OUT = -32768
OUT_NAME = "jeju_dem.npz"


def build(tif_bytes, out_dir):
    import numpy as np
    import tifffile
    from scipy import ndimage

    with tifffile.TiffFile(io.BytesIO(tif_bytes)) as tf:
        page = tf.pages[0]
        z = page.asarray().astype("float32")
        scale = page.tags["ModelPixelScaleTag"].value          # (경도 칸, 위도 칸, 0)
        tie = page.tags["ModelTiepointTag"].value              # (i, j, k, 경도, 위도, 높이)
        geo = getattr(tf, "geotiff_metadata", None) or {}
        nodata = page.tags["GDAL_NODATA"].value if "GDAL_NODATA" in page.tags else None
    dlon, dlat = float(scale[0]), float(scale[1])
    lon_ul, lat_ul = float(tie[3]), float(tie[4])
    # 칸 '가운데' 위치로 맞춤 (PixelIsArea 면 왼쪽 위 모서리라서 반 칸 옮김)
    rt = geo.get("GTRasterTypeGeoKey")
    try: is_point = int(rt) == 2
    except (TypeError, ValueError): is_point = False
    if not is_point:
        lon_ul, lat_ul = lon_ul + dlon / 2, lat_ul - dlat / 2

    bad = ~np.isfinite(z) | (z < -100) | (z > 2500)
    if nodata is not None:
        try: bad |= z == float(nodata)
        except ValueError: pass
    z[bad] = 0.0

    # 제주 부분만 자르기
    r0 = max(0, int((lat_ul - BBOX[1]) / dlat)); r1 = min(z.shape[0], int((lat_ul - BBOX[0]) / dlat) + 1)
    c0 = max(0, int((BBOX[2] - lon_ul) / dlon)); c1 = min(z.shape[1], int((BBOX[3] - lon_ul) / dlon) + 1)
    z, bad = z[r0:r1, c0:c1], bad[r0:r1, c0:c1]
    lat0, lon0 = lat_ul - r0 * dlat, lon_ul + c0 * dlon

    raw = z.copy()
    z = ndimage.grey_opening(z, size=(OPEN_PX, OPEN_PX))      # 건물·나무처럼 좁게 솟은 것 깎기
    z = ndimage.gaussian_filter(z, SMOOTH_SIGMA)
    land = (raw > 0.5) & ~bad
    out = np.where(land, np.round(np.clip(z, -50, 2000) * 10), NODATA_OUT).astype("int16")

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, OUT_NAME)
    res_m = dlat * 111195.0
    np.savez_compressed(path, z=out, lat0=lat0, lon0=lon0, dlat=dlat, dlon=dlon, nodata=NODATA_OUT,
                        source="Copernicus DEM GLO-30 (ESA)", res_m=res_m, src_res_m=res_m)
    print(f"✅ [Copernicus DEM] {path}: {out.shape[1]}x{out.shape[0]}칸, 약 {res_m:.0f}m 간격, "
          f"육지 {land.mean() * 100:.0f}%, 최고 {raw.max():.0f}m, 파일 {os.path.getsize(path) / 1e6:.1f}MB")
    return path


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
    try:
        print(f"⬇️ [Copernicus DEM] 내려받는 중: {URL}")
        with urllib.request.urlopen(URL, timeout=120) as r:
            data = r.read()
        build(data, out_dir)
    except Exception as e:
        # 실패해도 서버 만들기는 계속 (평지 길 기능만 꺼짐)
        print(f"⚠️ [Copernicus DEM] 만들지 못했어요 ({type(e).__name__}: {e}) → 평지 길 기능 없이 진행")
    return 0


if __name__ == "__main__":
    sys.exit(main())
