#include "../src/basehit_v2.hpp"
#include <cassert>
int main(){
 auto emit=[](const char* name){std::printf("fire(\"%s\")\n",name);};
 for(double v: {0.218125,0.3491582709942085,0.094,1.0,-0.30,-1.0}){std::printf("begin()\n");assert(basehit_v2::publish(0x12345,v,emit));std::printf("verify(%.17g)\n",v);}
 assert(!basehit_v2::publish(0,1,emit));assert(!basehit_v2::publish(1,0,emit));assert(!basehit_v2::publish(1,1.1,emit));assert(!basehit_v2::publish(1,NAN,emit));
}
