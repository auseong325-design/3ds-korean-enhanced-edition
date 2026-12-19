/*
 * 엇갈림 Mii 광장 후기 실행부가 추가 콘텐츠의 ｢구입함｣ 표시를 본체의 첫 티켓에만 기대지 않게 한다.
 *
 * 광장은 am:app의 ListDLCContentInfos(0x1003)와 FindDLCContentInfos(0x1002)가 돌려주는 콘텐츠 정보의
 * 표시(비트 0 설치됨, 비트 1 구입함)로 게임마다 열지·구입 안내를 낼지를 정한다. 순정 AM은 이 ｢구입함｣ 표시를
 * 그 타이틀의 첫 티켓 한 장의 권한 기록으로만 채운다(NATIVE_FIRM v32673 Process9의 0x080511B4: 티켓 정보 1장, 오프셋 0).
 * 그래서 본체에 추가 콘텐츠의 다른 티켓(e숍에서 받은 본체 귀속 티켓, 정발 추가 콘텐츠 CIA의 티켓)이 먼저
 * 있으면, 이 프로젝트의 CIA가 넣은 티켓이 모든 권한을 갖고 있어도 목록에는 ｢구입 안 함｣으로 나온다.
 * 콘텐츠를 실제로 열 때의 검사(AM의 CheckContentRights, FS의 콘텐츠 열기)는 모든 티켓을 차례로 본다.
 *
 * 여기서는 두 IPC 함수의 결과에서 ｢설치됨｣인 항목에 ｢구입함｣을 더한다. 설치되지 않은 항목은 그대로 둔다.
 * 실제 권한이 없는 콘텐츠는 이 표시와 상관없이 FS가 열어 주지 않는다.
 *
 * 두 함수는 실행부의 IPC 함수와 인자가 같다(AAPCS). 실행부에서는 그 IPC 함수를 부르는 한 곳씩의 bl을
 * 이 함수로 돌린다(k3ee/plaza_port.py의 install_rights_hook). plaza_am_list·plaza_am_find의 주소는
 * 링크할 때 준다.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;

struct content_info {       /* AM의 ContentInfo, 0x18바이트 */
    u16 index;
    u16 type;
    u32 id;
    u64 size;
    u8 flags;
    u8 pad[7];
};

#define INSTALLED 1
#define OWNED 2

int plaza_am_list(u32 *read, struct content_info *out, u32 count, u8 media, u64 title, u32 offset);
int plaza_am_find(struct content_info *out, u8 media, u64 title, const u16 *indices, u32 count);

static void own_installed(struct content_info *info, u32 count)
{
    for (u32 i = 0; i < count; i++) {
        if (info[i].flags & INSTALLED)
            info[i].flags |= OWNED;
    }
}

int plaza_list_rights(u32 *read, struct content_info *out, u32 count, u8 media, u64 title, u32 offset)
{
    int result = plaza_am_list(read, out, count, media, title, offset);
    if (result >= 0)
        own_installed(out, *read < count ? *read : count);
    return result;
}

int plaza_find_rights(struct content_info *out, u8 media, u64 title, const u16 *indices, u32 count)
{
    int result = plaza_am_find(out, media, title, indices, count);
    if (result >= 0)
        own_installed(out, count);
    return result;
}
