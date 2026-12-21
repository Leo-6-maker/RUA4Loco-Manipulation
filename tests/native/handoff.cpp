#include <thread>
#include <cassert>
#include <iostream>
#include <barrier>

using K = Input::Keyboard;
void legacy(){
    RL input;
    std::barrier gate(2);
    std::thread writer([&]{
        gate.arrive_and_wait();
        input.InjectKey("2");
        gate.arrive_and_wait();
    });
    assert(input.control.current_keyboard==K::None);
    gate.arrive_and_wait();
    gate.arrive_and_wait();
    assert(input.control.current_keyboard==K::Num2);
    input.control.ClearInput();
    assert(input.control.current_keyboard==K::None);
    writer.join();
    std::cout<<"legacy read=0 write=29 clear=0 next=0 lost=1\n";
}
int main(){legacy();}
