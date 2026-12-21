#pragma once
#include <atomic>
#include <cstdint>

// Local ticket, not an on-wire transaction ID. No wrapping within a session.
namespace handoff {
using Word = std::uint64_t;
static_assert(std::atomic<Word>::is_always_lock_free);
constexpr unsigned epoch(Word x) {return x >> 48;}
constexpr unsigned serial(Word x) {return (x >> 16) & 0xffffffffU;}
constexpr unsigned priority(Word x) {return (x >> 8) & 255;}
constexpr unsigned payload(Word x) {return x & 255;}
constexpr Word pack(unsigned era,unsigned seq,unsigned rank,unsigned data) {
    return (Word(era)<<48)|(Word(seq)<<16)|(rank<<8)|data;
}
struct Result {bool accepted; Word displaced;};
class Mailbox {
    std::atomic<Word> state{pack(1,0,0,0)};
public:
    unsigned generation() const {return epoch(state.load());}
    Result offer(Word request) {
        Word old=state.load();
        for (;;) {
            if(!payload(request)||epoch(old)!=epoch(request)||serial(old)>=serial(request)
               || (payload(old)&&priority(old)>=priority(request))) return {false,0};
            if(state.compare_exchange_weak(old,request))
                return {true,payload(old)?old:0};
        }
    }
    // One consumer. Take the entire generation and retain its high-water mark.
    Word take() {
        auto old=state.fetch_and(~Word(65535));
        return payload(old)?old:0;
    }
    Word reset() {
        auto old=state.exchange(pack(generation()+1,0,0,0));
        return payload(old)?old:0;
    }
};
}
