# -*- coding: utf-8 -*-
"""
[2026-10-15] 국토지리정보원 수치표고모델(DEM, .img) → 서버용 높이 지도(jeju_dem.npz) 만들기

  ※ 이 파일은 반드시 '내 컴퓨터'에서만 실행하세요.
     국토지리정보원 자료(측량성과)는 허가 없이 해외로 내보내면 안 되므로,
     원본 .img 파일과 결과 파일(jeju_dem.npz)은 다른 곳(클라우드·AI 등)에 올리지 않습니다.
     화면에 나오는 '요약 정보'(파일 개수, 좌표 방식, 높이 범위)만 공유하면 됩니다.

사용법 (jeju119 폴더에서):
  1) 처음 한 번:   python -m pip install rasterio
  2) 실행:         python dem_prepare.py "C:\\Users\\EunJung Lim\\Downloads\\DEM폴더"
     (폴더를 안 적으면 실행 후 물어봄)
  3) jeju119 폴더에 jeju_dem.npz 가 생기면 서버를 껐다 켜기 → 오르막/평지 기능이 켜짐
"""
import os, sys, glob, math

OUT_NAME = "jeju_dem.npz"
MIN_RES_M = 10.0             # 서버용 지도 칸 크기: 원본 칸의 1/3 (단, 10m보다 작게는 안 함)
                             #  예) 원본 5m → 10m 칸 / 원본 90m → 30m 칸 (더 잘게 나눠도 정확해지지 않고 메모리만 커짐)
NODATA_OUT = -32768          # 높이 정보가 없는 칸

CHECK_POINTS = {             # 결과가 맞는지 눈으로 확인할 곳 (대략적인 실제 높이)
    "탑동광장 (바닷가, 약 3~5m)": (33.5181, 126.5267),
    "제주시청 (약 40~50m)": (33.4996, 126.5312),
    "제주대학교 (약 250~300m)": (33.4559, 126.5619),
    "한라산 백록담 근처 (약 1,900m)": (33.3617, 126.5292),
    "서귀포시청 (약 50~60m)": (33.2541, 126.5601),
}


def main():
    try:
        import numpy as np
        import rasterio
        from rasterio.warp import reproject, transform_bounds, Resampling
        from rasterio.transform import from_origin
    except ImportError:
        print("❌ rasterio 가 설치되어 있지 않아요. 먼저 이렇게 실행해 주세요:\n   python -m pip install rasterio")
        return 1

    folder = sys.argv[1] if len(sys.argv) > 1 else input("DEM(.img) 파일이 들어 있는 폴더 경로: ").strip().strip('"')
    files = sorted(glob.glob(os.path.join(folder, "**", "*.img"), recursive=True))
    if not files:
        print(f"❌ '{folder}' 안에서 .img 파일을 찾지 못했어요. 압축을 풀었는지 확인해 주세요.")
        return 1

    print("=" * 64)
    print(f" 국토지리정보원 DEM 요약  (이 부분만 복사해서 공유하면 돼요)")
    print("=" * 64)
    print(f"• .img 파일 개수: {len(files)}개")
    srcs, crs_set, res_set = [], set(), set()
    lat_min, lat_max, lon_min, lon_max = 90, -90, 180, -180
    for f in files:
        try:
            ds = rasterio.open(f)
        except Exception as e:
            print(f"  - {os.path.basename(f)}: 열 수 없음 ({e})")
            continue
        crs = ds.crs.to_string() if ds.crs else "알 수 없음"
        crs_set.add(crs)
        res_set.add((round(abs(ds.res[0]), 2), round(abs(ds.res[1]), 2)))
        b = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds) if ds.crs else None
        if b:
            lon_min, lat_min = min(lon_min, b[0]), min(lat_min, b[1])
            lon_max, lat_max = max(lon_max, b[2]), max(lat_max, b[3])
        sample = ds.read(1, out_shape=(1, max(1, ds.height // 20), max(1, ds.width // 20)), masked=True)
        zmin = float(sample.min()) if sample.count() else float("nan")
        zmax = float(sample.max()) if sample.count() else float("nan")
        print(f"  - {os.path.basename(f)}: {ds.width}x{ds.height}칸, 칸 크기 {abs(ds.res[0]):g}m, "
              f"높이 {zmin:.0f}~{zmax:.0f}m, 빈칸값 {ds.nodata}, 자료형 {ds.dtypes[0]}")
        srcs.append(ds)
    if not srcs:
        print("❌ 읽을 수 있는 파일이 없어요.")
        return 1
    print(f"• 좌표 방식: {', '.join(sorted(crs_set))}")
    print(f"• 원본 칸 크기: {', '.join(f'{a:g}m' for a, _ in sorted(res_set))}")
    print(f"• 덮는 범위: 위도 {lat_min:.3f}~{lat_max:.3f}, 경도 {lon_min:.3f}~{lon_max:.3f}")
    if "알 수 없음" in crs_set:
        print("❌ 좌표 방식 정보가 없는 파일이 있어요. .img 옆에 있던 다른 파일(.rrd, .aux.xml 등)도 같은 폴더에 있는지 확인해 주세요.")
        return 1

    # 위도·경도 격자로 옮겨 담기 → 서버는 numpy 만으로 높이를 읽을 수 있음
    src_res = min(a for a, _ in res_set)
    TARGET_RES_M = max(MIN_RES_M, src_res / 3.0)
    if src_res > 30:
        print(f"⚠️ 원본 칸 크기가 {src_res:g}m라서 큰 오르막·내리막(동네 단위)은 잡히지만, 100m보다 짧은 언덕이나 골목 경사는 덜 잡혀요.\n"
              f"   더 정확하게 하려면 국토정보플랫폼에서 '5m' 수치표고모델을 받아 다시 실행하세요.")
    dlat = TARGET_RES_M / 111195.0
    dlon = TARGET_RES_M / (111195.0 * math.cos(math.radians((lat_min + lat_max) / 2)))
    rows = int(math.ceil((lat_max - lat_min) / dlat)) + 1
    cols = int(math.ceil((lon_max - lon_min) / dlon)) + 1
    print(f"• 서버용 지도: {cols}x{rows}칸 (약 {TARGET_RES_M:g}m 칸), 메모리 약 {rows * cols * 2 / 1e6:.0f}MB")
    dst_transform = from_origin(lon_min, lat_max, dlon, dlat)
    out = np.full((rows, cols), np.nan, dtype="float32")
    for ds in srcs:
        part = np.full((rows, cols), np.nan, dtype="float32")
        reproject(source=rasterio.band(ds, 1), destination=part, src_nodata=ds.nodata,
                  dst_transform=dst_transform, dst_crs="EPSG:4326", dst_nodata=np.nan,
                  resampling=Resampling.bilinear)
        fill = np.isnan(out) & ~np.isnan(part)
        out[fill] = part[fill]
    valid = ~np.isnan(out)
    # 바다 등 이상한 값 정리 (해수면 아래 -50m 이하, 2000m 이상은 빈칸으로)
    bad = valid & ((out < -50) | (out > 2000))
    out[bad] = np.nan
    valid = ~np.isnan(out)
    z = np.where(valid, np.round(out * 10), NODATA_OUT).astype("int16")      # 0.1m 단위 정수로 저장
    print(f"• 높이가 있는 칸 비율: {valid.mean() * 100:.1f}% (나머지는 바다나 자료 없는 곳)")
    if valid.any():
        print(f"• 전체 높이 범위: {np.nanmin(out):.1f}m ~ {np.nanmax(out):.1f}m")

    print("• 확인용 지점 높이:")
    for name, (la, lo) in CHECK_POINTS.items():
        r, c = int((lat_max - la) / dlat), int((lo - lon_min) / dlon)
        if 0 <= r < rows and 0 <= c < cols and z[r, c] != NODATA_OUT:
            print(f"    {name}: {z[r, c] / 10:.1f}m")
        else:
            print(f"    {name}: (받은 범위 밖)")

    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), OUT_NAME)
    np.savez_compressed(out_path, z=z, lat0=lat_max, lon0=lon_min, dlat=dlat, dlon=dlon, nodata=NODATA_OUT,
                        source="국토지리정보원 수치표고모델(DEM)", files=len(srcs), res_m=TARGET_RES_M, src_res_m=src_res)
    print("=" * 64)
    print(f"✅ 저장 완료: {out_path} ({os.path.getsize(out_path) / 1e6:.1f}MB)")
    print("   서버를 껐다 켜면 오르막/평지 기능이 켜져요. 이 파일은 다른 곳에 올리지 마세요.")
    return 0


if __name__ == "__main__":
    code = main()
    if os.name == "nt" and len(sys.argv) <= 1:
        input("\n엔터를 누르면 창이 닫혀요...")
    sys.exit(code)
